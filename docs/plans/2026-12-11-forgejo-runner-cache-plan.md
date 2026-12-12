# Forgejo runner cache server Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the four Forgejo runners one shared actions cache server that survives restarts.

**Architecture:** A new single-replica `forgejo-runner-cache` HelmRelease (app-template 5.4.0) runs `forgejo-runner cache-server` with a 10Gi `sunbeam-nfs-csi` PVC and a ClusterIP Service on 8080. The runners keep their generated `config.yml`; two extra `sed` expressions in the init container set `cache.external_server` and `cache.secret`, so each runner proxies to the shared server instead of spawning its own.

**Tech Stack:** Flux HelmRelease, bjw-s app-template 5.4.0, Forgejo runner 13.3.0, SOPS/age, democratic-csi NFS.

**Spec:** `docs/plans/2026-12-11-forgejo-runner-cache-design.md`

## Global Constraints

- Runner image: `code.forgejo.org/forgejo/runner:13.3.0` (same tag as `release.yml`).
- Storage class: `sunbeam-nfs-csi`, access mode `ReadWriteOnce`, size `10Gi`.
- Service DNS name inside the namespace: `forgejo-runner-cache:8080`.
- `CACHE_SECRET` lives in `secrets-forgejo-runner` and must be hex (`openssl rand -hex 32`) so it is safe inside the `sed` replacement.
- Containers run as uid 1000 with `readOnlyRootFilesystem: true`; the cache dir must be the PVC mount.
- Never push to `mainline`; work on a branch, one squashed commit per the repo rules.

## Review Focus

- The runner's `secret` and the server's `secret` must be identical, or every cache request fails MAC validation with 403.
- A missing or unreachable cache server must leave jobs running (cold cache), never break the job.
- The PVC must be writable by uid 1000 on NFS; otherwise the server exits on `bolt.db`.
- Adding a second controller to the existing release would rename its StatefulSet (`forgejo-runner` → `forgejo-runner-main`), so the cache server must be its own release.
- `cache.host` stays auto-detected; job containers use `container.network: host`, so the runner's random proxy port is reachable at the pod IP. Do not pin ports.

---

### Task 1: Add the shared cache secret

**Files:**
- Modify: `clusters/home/apps/development/forgejo/runner/secrets-forgejo-runner.sops.yml`

**Interfaces:**
- Produces: `stringData.CACHE_SECRET` in Secret `forgejo/secrets-forgejo-runner`, consumed by the cache server (Task 2) and the runner init container (Task 3, which uses `envFrom`).

- [ ] **Step 1: Generate a hex secret**

Run: `openssl rand -hex 32`
Expected: 64 hex characters. Keep it in `$CACHE_SECRET` for the next steps.

- [ ] **Step 2: Add the key and re-encrypt**

```bash
cd clusters/home/apps/development/forgejo/runner
sops -d secrets-forgejo-runner.sops.yml > /tmp/runner-secret.yml
sed -i '' "/^  RUNNER_TOKEN:/a\\
  CACHE_SECRET: $CACHE_SECRET
" /tmp/runner-secret.yml
sops -e /tmp/runner-secret.yml > secrets-forgejo-runner.sops.yml
rm /tmp/runner-secret.yml
```

- [ ] **Step 3: Verify the secret decrypts with all three keys**

Run: `sops -d secrets-forgejo-runner.sops.yml`
Expected: `RUNNER_INSTANCE`, `RUNNER_TOKEN`, `CACHE_SECRET` all present, no `ENC[` markers.

- [ ] **Step 4: Commit**

```bash
git add secrets-forgejo-runner.sops.yml
git commit -m "feat(forgejo-runner): add shared cache secret"
```

---

### Task 2: Deploy the cache server

**Files:**
- Create: `clusters/home/apps/development/forgejo/runner/cache-release.yml`
- Modify: `clusters/home/apps/development/forgejo/runner/kustomization.yml`

**Interfaces:**
- Consumes: `secrets-forgejo-runner` with `CACHE_SECRET` (Task 1).
- Produces: Deployment + Service `forgejo-runner-cache` on port `8080`, PVC `forgejo-runner-cache` mounted at `/data`.

- [ ] **Step 1: Create `cache-release.yml`**

```yaml
---
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: forgejo-runner-cache
  namespace: forgejo
spec:
  interval: 30m
  chart:
    spec:
      chart: app-template
      version: 5.4.0
      sourceRef:
        kind: HelmRepository
        name: bjw-s
        namespace: flux-system
  install:
    remediation:
      retries: 3
  upgrade:
    cleanupOnFail: true
    remediation:
      strategy: rollback
      retries: 3
  values:
    controllers:
      cache:
        containers:
          cache:
            image:
              repository: code.forgejo.org/forgejo/runner
              tag: 13.3.0
            command:
              - /bin/bash
              - -c
            args:
              - |
                exec forgejo-runner cache-server --dir /data --port 8080 --secret "$CACHE_SECRET"
            env:
              - name: CACHE_SECRET
                valueFrom:
                  secretKeyRef:
                    name: secrets-forgejo-runner
                    key: CACHE_SECRET
            probes:
              readiness:
                enabled: true
                type: TCP
                port: 8080
            securityContext:
              allowPrivilegeEscalation: false
              capabilities:
                drop:
                  - ALL
              privileged: false
              readOnlyRootFilesystem: true
              runAsNonRoot: true
              seccompProfile:
                type: RuntimeDefault
            resources:
              requests:
                memory: 32Mi
                cpu: 10m
              limits:
                memory: 256Mi
    service:
      main:
        ports:
          http:
            port: 8080
    persistence:
      data:
        type: persistentVolumeClaim
        storageClass: sunbeam-nfs-csi
        accessMode: ReadWriteOnce
        size: 10Gi
        globalMounts:
          - path: /data
```

- [ ] **Step 2: Register it in the kustomization**

```yaml
resources:
  - cache-release.yml
  - secrets-forgejo-runner.sops.yml
  - release.yml
```

- [ ] **Step 3: Verify the manifests render**

Run: `kubectl kustomize clusters/home/apps/development/forgejo/runner | grep -A2 'name: forgejo-runner-cache'`
Expected: the HelmRelease appears. Then render the chart values locally:

```bash
helm template forgejo-runner-cache app-template --repo https://bjw-s-labs.github.io/helm-charts --version 5.4.0 \
  -f <(yq '.spec.values' clusters/home/apps/development/forgejo/runner/cache-release.yml)
```
Expected: `Deployment`, `Service forgejo-runner-cache` (selector `app.kubernetes.io/name: forgejo-runner-cache`, port 8080), `PersistentVolumeClaim forgejo-runner-cache`, and the container mounting the PVC at `/data`.

- [ ] **Step 4: Commit**

```bash
git add cache-release.yml kustomization.yml
git commit -m "feat(forgejo-runner): add shared actions cache server"
```

---

### Task 3: Point the runners at the cache server

**Files:**
- Modify: `clusters/home/apps/development/forgejo/runner/release.yml:42-56` (init container `args` block)

**Interfaces:**
- Consumes: `forgejo-runner-cache:8080` (Task 2), `CACHE_SECRET` (Task 1).
- Produces: generated `/data/config.yml` with `cache.external_server` and `cache.secret` set; the internal cache server is not spawned.

- [ ] **Step 1: Add the two sed expressions**

Append to the existing `sed -i` chain, after the line that sets `labels:`:

```yaml
                sed -i -e "s|^  external_server: \"\"$|  external_server: http://forgejo-runner-cache:8080/|" /data/config.yml ;
                # CACHE_SECRET stays hex: substituted unescaped into the next sed.
                sed -i -e "s|^  secret: \"\"$|  secret: $CACHE_SECRET|" /data/config.yml ;
                grep -q "^  external_server: http://forgejo-runner-cache:8080/$" /data/config.yml \
                  || echo "WARN: cache external_server not set, runners fall back to per-pod cache" >&2
```

`generate-config` emits `  external_server: ""` and `  secret: ""` (two spaces, `cache:` block). The pattern must not match `  secret_url: ""`.

- [ ] **Step 2: Verify the patterns match the generated file**

Run on a running runner pod with the current image:

```bash
kubectl -n forgejo exec forgejo-runner-0 -c runner -- sh -c 'grep -nE "^  (external_server|secret|secret_url):" /data/config.yml'
```
Expected: `external_server: ""` and `secret: ""` on two-space indentation, plus `secret_url: ""`. The new expressions match the first two only.

- [ ] **Step 3: Verify the rendered config after rollout (Task 4 does the deploy)**

`kubectl -n forgejo exec forgejo-runner-0 -c runner -- sh -c 'sed -n "/^cache:/,/^container:/p" /data/config.yml | grep -E "^  (external_server|secret|enabled):"'`
Expected: `enabled: true`, `external_server: http://forgejo-runner-cache:8080/`, `secret: <hex>`, and no internal cache dir in use.

- [ ] **Step 4: Commit**

```bash
git add release.yml
git commit -m "feat(forgejo-runner): use the shared cache server"
```

---

### Task 4: Ship and verify live

**Files:** none (cluster operations).

- [ ] **Step 1: Squash and open the PR**

```bash
git rebase -i mainline   # squash to one commit
git push -u origin forgejo-runner-cache
```

Open the PR and stop (no merge without approval).

- [ ] **Step 2: After the merge to `mainline`, reconcile**

Flux only follows `mainline`. Reconciling before the merge succeeds and shows Ready for the old state, so it proves nothing.

```bash
flux reconcile source git flux-system
flux reconcile kustomization apps --with-source
flux get helmreleases -n forgejo
```
Expected: `forgejo-runner-cache` and `forgejo-runner` Ready=True.

- [ ] **Step 3: Verify the cache server is up and writing to the PVC**

```bash
kubectl -n forgejo get pods,pvc -l app.kubernetes.io/name=forgejo-runner-cache
kubectl -n forgejo logs deploy/forgejo-runner-cache
```
Expected: pod Running, PVC Bound, log line `cache server is listening on http://<pod-ip>:8080`.

- [ ] **Step 4: Verify the runners rolled and point at it**

```bash
kubectl -n forgejo exec forgejo-runner-0 -c runner -- \
  sh -c 'sed -n "/^cache:/,/^container:/p" /data/config.yml | grep -E "^  (external_server|secret):"'
kubectl -n forgejo logs forgejo-runner-0 -c runner --tail=50 | grep -i cache
```
Expected: `external_server: http://forgejo-runner-cache:8080/`, a 64-char hex `secret`, no `Could not start the cache server`.

- [ ] **Step 5: Confirm an end-to-end cache round trip on the next workflow**

After the next workflow that uses `actions/cache` (or `setup-python`/`setup-go` with caching), run:

```bash
kubectl -n forgejo exec deploy/forgejo-runner-cache -- sh -c 'find /data -maxdepth 2 | head'
```
Expected: `bolt.db` and a `cache/` directory with entries. If the job logged `Failed to restore` / 403, the runner and server secrets differ — fix Task 1, not the code.

Merging changes the runner pod template, so all four runners roll and in-flight jobs are killed. Merge when CI is idle.

---

## Self-Review

- Spec covered: shared server (Task 2), runners pointed at it (Task 3), secret (Task 1), deploy + verification (Task 4). Rejected alternatives stay in the design doc.
- No task renames existing objects; Task 2 is additive, Task 3 changes only the init container.
- Values in the plan are the ones rendered and checked against app-template 5.4.0 (Deployment/Service/PVC all named `forgejo-runner-cache`).
- Rollback: delete `cache-release.yml` from the kustomization and revert the two `sed` lines; runners return to per-pod caches, nothing is migrated.
