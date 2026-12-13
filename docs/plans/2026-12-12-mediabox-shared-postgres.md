# Mediabox Shared PostgreSQL Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the four per-app CloudNative PG clusters in `mediabox` with one `cnpg-mediabox` cluster holding all five app databases, cutting 8 Postgres pods (~800Mi RSS) to 1 (~170Mi).

**Architecture:** One CNPG cluster, one instance, one barman sidecar, one `ScheduledBackup` at `serverName: mediabox`. `bootstrap.initdb` creates the `mediabox` owner and database; `postInitSQL` creates `sonarr_main`, `radarr_main`, `prowlarr_main`, `bazarr_main`, `bazarr_log`, all owned by `mediabox`. Every app keeps its existing `MAINDB`/`LOG_DB` values and switches its `host`/`user`/`password` refs from `cnpg-<app>-app` to the auto-generated `cnpg-mediabox-app`. Data is copied with `pg_dump | pg_restore` before the old clusters are pruned, so watch history survives.

**Tech Stack:** Flux CD, CloudNative PG operator 1.31.0 (chart 0.30.0), `ghcr.io/cloudnative-pg/postgresql:16.15`, barman-cloud plugin, `sunbeam-nfs-csi`, SOPS/age.

**Spec:** design approved in conversation on 2026-12-12 (no separate spec file; the constraints below are the design). Live measurements it rests on: 8 CNPG pods = 663Mi `postgres` + 139Mi `plugin-barman-cloud`; no resource requests on any of them; 8×4Gi data and 8×10Gi WAL PVCs.

## Global Constraints

- Namespace `mediabox` only. No change to `networkpolicy.yml`, `objectstore.yml`, `secrets-cloudnativepg-r2.sops.yml`, or any other namespace.
- Image stays `ghcr.io/cloudnative-pg/postgresql:16.15`; keep the existing `postgresql.parameters` block verbatim (`wal_compression: zstd`, `wal_keep_size: 1GB`, `max_wal_size: 2GB`, `checkpoint_completion_target: 0.9`, `archive_timeout: 300s`).
- New cluster: `instances: 1`, data `16Gi` (sum of the four current 4Gi PVCs), WAL `10Gi`. Drop `primaryUpdateStrategy`, `primaryUpdateMethod` and `affinity`; they are meaningless at one instance.
- Exactly one app role: `mediabox`, the initdb owner. Its password comes from the CNPG-generated `cnpg-mediabox-app` secret. Do not add SOPS secrets or `managed.roles`.
- `serverName: mediabox` for barman. No existing cluster uses that name.
- Database names are unchanged: `sonarr_main`, `radarr_main`, `prowlarr_main`, `bazarr_main`, `bazarr_log`.
- Two PRs, because the new cluster must exist before data can be copied into it. Each PR is one commit (`feat(mediabox): ...` / `refactor(mediabox): ...`).
- Never push to `mainline`; open the PR and stop.

## Review Focus

- **Objects restored as `postgres` while the app connects as `mediabox`** — the app would fail with `permission denied for table`. Pinned by the ownership steps in Task 3 and the `pg_stat_activity` check in Task 5.
- **`bazarr_log` forgotten** — Bazarr logs every subtitle fetch there and starts with errors. Pinned by the explicit five-database list and per-database table-count check in Task 3.
- **Old clusters pruned before the copy** — history would be gone with no source left. Pinned by keeping all deletions in PR 2, which merges only after Task 3.
- **Re-running the copy into a non-empty database** — `pg_restore` aborts on existing objects. Pinned by `--clean --if-exists` in Task 3.
- **Apps flipped before `cnpg-mediabox-app` exists** — pods crash-loop on a missing secret. Pinned by Task 2 Step 4.

---

### Task 1: Add the shared cluster and its backup (PR 1)

**Files:**
- Create: `clusters/home/apps/mediabox/cnpg-mediabox.yml`
- Create: `clusters/home/apps/mediabox/backup-mediabox.yml`
- Modify: `clusters/home/apps/mediabox/kustomization.yml:1-16`

**Interfaces:**
- Produces: Cluster `cnpg-mediabox` in namespace `mediabox`; services `cnpg-mediabox-rw`/`-ro`; generated Secret `cnpg-mediabox-app` with keys `host`, `port`, `user`, `password`, `dbname`, `uri`, `jdbc-uri`.
- Produces: `ScheduledBackup` `mediabox-backup` writing to `s3://layertwo-dev-cloudnativepg/mediabox/`.

- [ ] **Step 1: Write `cnpg-mediabox.yml`**

```yaml
---
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata:
  name: cnpg-mediabox
  namespace: mediabox
spec:
  instances: 1
  imageName: ghcr.io/cloudnative-pg/postgresql:16.15
  bootstrap:
    initdb:
      database: mediabox
      owner: mediabox
      postInitSQL:
        - CREATE DATABASE sonarr_main OWNER mediabox;
        - CREATE DATABASE radarr_main OWNER mediabox;
        - CREATE DATABASE prowlarr_main OWNER mediabox;
        - CREATE DATABASE bazarr_main OWNER mediabox;
        - CREATE DATABASE bazarr_log OWNER mediabox;
  storage:
    storageClass: sunbeam-nfs-csi
    size: 16Gi
  walStorage:
    storageClass: sunbeam-nfs-csi
    size: 10Gi
  postgresql:
    parameters:
      wal_compression: zstd
      # WAL management parameters to prevent disk space issues
      wal_keep_size: "1GB"
      max_wal_size: "2GB"
      checkpoint_completion_target: "0.9"
      archive_timeout: "300s"
  plugins:
    - name: barman-cloud.cloudnative-pg.io
      isWALArchiver: true
      parameters:
        barmanObjectName: cloudnativepg-r2
        serverName: mediabox
```

- [ ] **Step 2: Write `backup-mediabox.yml`**

```yaml
---
apiVersion: postgresql.cnpg.io/v1
kind: ScheduledBackup
metadata:
  name: mediabox-backup
  namespace: mediabox
spec:
  # UTC. 02:30 Pacific, after the VolSync window.
  schedule: "0 30 10 * * *"
  immediate: true
  backupOwnerReference: self
  cluster:
    name: cnpg-mediabox
  method: plugin
  pluginConfiguration:
    name: barman-cloud.cloudnative-pg.io
```

- [ ] **Step 3: Add both to `clusters/home/apps/mediabox/kustomization.yml`**

Append `  - cnpg-mediabox.yml` and `  - backup-mediabox.yml` to the `resources` list.

- [ ] **Step 4: Validate the manifest renders**

Run: `kubectl kustomize clusters/home/apps/mediabox | grep -E '^  name: (cnpg-mediabox|mediabox-backup)$'`
Expected: both names printed, nothing about `instances: 2`.

Run: `kubectl kustomize clusters/home/apps/mediabox | grep -c 'cnpg-mediabox'`
Expected: a count of at least 4.

- [ ] **Step 5: Validate server-side (safe, applies nothing)**

Run: `kubectl kustomize clusters/home/apps/mediabox > /tmp/mediabox.yaml && kubectl apply --dry-run=server -f /tmp/mediabox.yaml 2>&1 | tail -5`
Expected: no `Error`, no `unknown field`.

- [ ] **Step 6: Commit and open PR 1**

```bash
git add clusters/home/apps/mediabox/cnpg-mediabox.yml clusters/home/apps/mediabox/backup-mediabox.yml clusters/home/apps/mediabox/kustomization.yml
git commit -m "feat(mediabox): add shared CNPG cluster for the app databases"
git push -u origin HEAD
gh pr create --fill --title "feat(mediabox): add shared CNPG cluster for the app databases"
```
Stop here; merging is the user's call.

---

### Task 2: Roll out the new cluster (after PR 1 merges)

**Files:** none.

**Interfaces:**
- Consumes: cluster `cnpg-mediabox` from Task 1.
- Produces: ready cluster and Secret `cnpg-mediabox-app` for Tasks 3 and 4.

- [ ] **Step 1: Reconcile Flux and wait for the cluster**

```bash
flux reconcile source git flux-system
flux reconcile kustomization apps
kubectl wait --for=condition=Ready cluster/cnpg-mediabox -n mediabox --timeout=10m
```
Expected: `cluster.postgresql.cnpg.io/cnpg-mediabox condition met`.

- [ ] **Step 2: Confirm every database exists**

```bash
kubectl exec -n mediabox cnpg-mediabox-1 -c postgres -- psql -U postgres -Atc \
  "select datname from pg_database where datname in ('sonarr_main','radarr_main','prowlarr_main','bazarr_main','bazarr_log') order by 1"
```
Expected: all five names, one per line.

- [ ] **Step 3: Confirm the backup sidecar is archiving**

```bash
kubectl get cluster -n mediabox cnpg-mediabox -o jsonpath='{.status.conditions[?(@.type=="ContinuousArchiving")].status}'
```
Expected: `True`.

- [ ] **Step 4: Confirm the app secret exists**

```bash
kubectl get secret -n mediabox cnpg-mediabox-app -o jsonpath='{.data.host}'
```
Expected: a non-empty base64 host ending in `.mediabox.svc`, not an empty line or `secret "cnpg-mediabox-app" not found`.

---

### Task 3: Copy the data into the new cluster

**Files:** none. This task is re-runnable; run it again immediately before merging PR 2.

**Interfaces:**
- Consumes: old clusters `cnpg-{sonarr,radarr,prowlarr,bazarr}` and new cluster `cnpg-mediabox`.
- Produces: five databases in `cnpg-mediabox` with all objects owned by `mediabox`.

- [ ] **Step 1: Copy each database**

Run from the repo root. `pg_restore --clean --if-exists` makes a re-run replace the previous copy instead of failing on existing objects.

```bash
set -euo pipefail
new=$(kubectl get cluster.cnpg.io -n mediabox cnpg-mediabox -o jsonpath='{.status.currentPrimary}')
dbs="sonarr:sonarr_main radarr:radarr_main prowlarr:prowlarr_main bazarr:bazarr_main bazarr:bazarr_log"
for pair in $dbs; do
  app=${pair%%:*}; db=${pair##*:}
  old=$(kubectl get cluster.cnpg.io -n mediabox "cnpg-$app" -o jsonpath='{.status.currentPrimary}')
  echo "== $db ($old -> $new)"
  kubectl exec -n mediabox "$old" -c postgres -- pg_dump -U postgres -Fc "$db" \
    | kubectl exec -i -n mediabox "$new" -c postgres -- pg_restore -U postgres --no-owner --clean --if-exists -d "$db"
done
```
Expected: five `== <db>` lines. `pg_restore` may print `NOTICE: ... does not exist, skipping` on the first run; no `ERROR`.

- [ ] **Step 2: Hand every object to `mediabox`**

```bash
new=$(kubectl get cluster.cnpg.io -n mediabox cnpg-mediabox -o jsonpath='{.status.currentPrimary}')
for db in sonarr_main radarr_main prowlarr_main bazarr_main bazarr_log; do
  kubectl exec -n mediabox "$new" -c postgres -- psql -q -U postgres -d "$db" -c 'REASSIGN OWNED BY postgres TO mediabox;'
  kubectl exec -n mediabox "$new" -c postgres -- psql -q -U postgres -d postgres -c "ALTER DATABASE $db OWNER TO mediabox;"
done
```
Expected: no output beyond `ALTER DATABASE`.

- [ ] **Step 3: Prove the copy is complete**

Compare public-table counts, old against new. Each pair must match.

```bash
new=$(kubectl get cluster.cnpg.io -n mediabox cnpg-mediabox -o jsonpath='{.status.currentPrimary}')
count() { kubectl exec -n mediabox "$1" -c postgres -- psql -At -U postgres -d "$2" -c "select count(*) from information_schema.tables where table_schema='public'"; }
for pair in sonarr:sonarr_main radarr:radarr_main prowlarr:prowlarr_main bazarr:bazarr_main bazarr:bazarr_log; do
  app=${pair%%:*}; db=${pair##*:}
  old=$(kubectl get cluster.cnpg.io -n mediabox "cnpg-$app" -o jsonpath='{.status.currentPrimary}')
  echo "$db old=$(count "$old" "$db") new=$(count "$new" "$db")"
done
```
Expected: `old` and `new` equal on every line, and none of them zero.

- [ ] **Step 4: Prove the app role can read the restored data**

```bash
new=$(kubectl get cluster.cnpg.io -n mediabox cnpg-mediabox -o jsonpath='{.status.currentPrimary}')
kubectl exec -n mediabox "$new" -c postgres -- psql -U postgres -d sonarr_main -c 'SET ROLE mediabox; SELECT count(*) FROM "Series";'
```
Expected: a row count, not `permission denied`.

---

### Task 4: Flip the apps and remove the old clusters (PR 2)

**Files:**
- Modify: the `env:` block of `clusters/home/apps/mediabox/{sonarr,radarr,prowlarr,bazarr}/release.yml`
- Modify: `clusters/home/apps/mediabox/{sonarr,radarr,prowlarr,bazarr}/kustomization.yml`
- Delete: `clusters/home/apps/mediabox/{sonarr,radarr,prowlarr,bazarr}/cnpg-*.yml`
- Delete: `clusters/home/apps/mediabox/{sonarr,radarr,prowlarr,bazarr}/backup.yml`
- Modify: `docs/backup-strategy.md:59-62`
- Modify: `docs/storage.md:66`
- Modify: `AGENTS.md` (mediabox entry in the namespaces table)

**Interfaces:**
- Consumes: Secret `cnpg-mediabox-app` from Task 2; copied databases from Task 3.

- [ ] **Step 1: Point all four releases at the shared secret**

In each `release.yml`, change every `secretKeyRef.name: cnpg-<app>-app` to `name: cnpg-mediabox-app`. Leave `key:` and every `MAINDB`/`LOG_DB` value untouched. Bazarr has three refs (`HOST`, `USER`, `PASSWORD`); the other three have three each.

Run: `grep -rn 'cnpg-\(sonarr\|radarr\|prowlarr\|bazarr\)-app' clusters/home/apps/mediabox`
Expected after the edit: no matches.

- [ ] **Step 2: Remove the old clusters from their kustomizations**

Delete `cnpg-sonarr.yml`/`cnpg-radarr.yml`/`cnpg-prowlarr.yml`/`cnpg-bazarr.yml` and `backup.yml` from each app directory, and remove the two matching `resources:` lines from each `kustomization.yml`.

Run: `kubectl kustomize clusters/home/apps/mediabox | grep -c 'kind: Cluster'`
Expected: `1`.

Run: `kubectl kustomize clusters/home/apps/mediabox | grep -c 'kind: ScheduledBackup'`
Expected: `1`.

- [ ] **Step 3: Update the docs**

- `docs/backup-strategy.md`: replace the four `cnpg-{bazarr,prowlarr,radarr,sonarr}` rows with one row `| \`cnpg-mediabox\` | mediabox | mediabox |`.
- `docs/storage.md:66`: drop `cnpg-sonarr`, `cnpg-radarr`, `cnpg-bazarr`, `cnpg-prowlarr` from the cluster list and add `cnpg-mediabox`.
- `AGENTS.md`: in the namespaces table, change the mediabox line's `(+ per-app Postgres)` to `(+ one shared Postgres)`.

Run: `grep -rn 'cnpg-\(sonarr\|radarr\|prowlarr\|bazarr\)' docs AGENTS.md`
Expected: no matches.

- [ ] **Step 4: Validate and commit**

Run: `kubectl kustomize clusters/home/apps/mediabox > /tmp/mediabox.yaml && kubectl apply --dry-run=server -f /tmp/mediabox.yaml 2>&1 | grep -i error`
Expected: no output.

```bash
git add -A clusters/home/apps/mediabox docs AGENTS.md
git commit -m "refactor(mediabox): serve all app databases from one CNPG cluster"
git push -u origin HEAD
gh pr create --fill --title "refactor(mediabox): serve all app databases from one CNPG cluster"
```
Re-run Task 3 Steps 1-4 immediately before the merge, then stop.

---

### Task 5: Verify the cutover and reclaim the old storage (after PR 2 merges)

**Files:** none.

- [ ] **Step 1: Reconcile and wait for the four apps**

```bash
flux reconcile source git flux-system
flux reconcile kustomization apps
for d in sonarr radarr prowlarr bazarr; do kubectl rollout status deploy/$d -n mediabox --timeout=5m; done
```
Expected: four `successfully rolled out` lines.

- [ ] **Step 2: Confirm the apps are actually connected to the new cluster**

```bash
new=$(kubectl get cluster.cnpg.io -n mediabox cnpg-mediabox -o jsonpath='{.status.currentPrimary}')
kubectl exec -n mediabox "$new" -c postgres -- psql -U postgres -Atc \
  "select datname, count(*) from pg_stat_activity where datname in ('sonarr_main','radarr_main','prowlarr_main','bazarr_main','bazarr_log') group by 1 order by 1"
```
Expected: one line per database with a count of 1 or more.

- [ ] **Step 3: Confirm no app is talking to a database that no longer exists**

```bash
for d in sonarr radarr prowlarr bazarr; do
  echo "== $d"
  kubectl logs -n mediabox deploy/$d --since=10m \
    | grep -iE 'password authentication failed|does not exist|permission denied' || echo clean
done
```
Expected: four `clean` lines.

- [ ] **Step 4: Confirm the old clusters and their PVCs are gone**

```bash
kubectl get cluster -n mediabox
kubectl get pvc -n mediabox
```
Expected: clusters list shows only `cnpg-mediabox`; PVCs show only `cnpg-mediabox-1` and its WAL volume. If an old PVC survives Flux prune, delete it by hand:

```bash
kubectl delete pvc -n mediabox -l cnpg.io/cluster=cnpg-sonarr
kubectl delete pvc -n mediabox -l cnpg.io/cluster=cnpg-radarr
kubectl delete pvc -n mediabox -l cnpg.io/cluster=cnpg-prowlarr
kubectl delete pvc -n mediabox -l cnpg.io/cluster=cnpg-bazarr
```

- [ ] **Step 5: Record the measurements**

```bash
kubectl top pods -n mediabox | grep cnpg-mediabox
```
Expected: one pod, roughly `postgres` 120-170Mi plus `plugin-barman-cloud` ~20Mi. Report the number in the PR or commit message so the saving is on record.

---

## Out of Scope

- The four old R2 prefixes (`sonarr/`, `radarr/`, `prowlarr/`, `bazarr/`) stop being written but are not deleted. Remove them from the bucket by hand once `mediabox/` has a verified restore.
- No restore drill is scheduled. The first real test of `mediabox/` is the next restore you need.
- Resource requests/limits are still absent from the CNPG pods; adding them is a separate change.
