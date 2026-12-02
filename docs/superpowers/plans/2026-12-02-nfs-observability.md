# NFS Observability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add two authenticated Grafana frontends backed by single NFS-hosted VictoriaMetrics/VictoriaLogs databases, broad log collection, and verified Garage backups.

**Architecture:** Grafana shares one CNPG database; VictoriaMetrics scrapes exporters directly, and per-node Alloy sends logs to VictoriaLogs. Each telemetry database owns one NFS PVC. Backup Jobs read immutable application snapshots and write marked, retained backup sets to Garage; S3 is not primary storage.

**Tech Stack:** Flux HelmReleases, Kustomize, Grafana, VictoriaMetrics, VictoriaLogs, Alloy, CloudNativePG, Traefik, MetalLB, SOPS, Python standard-library unittest plus the available PyYAML parser, vmbackup, rclone.

**Spec:** `docs/superpowers/specs/2026-12-01-nfs-observability-design.md` (approved 2026-12-02).

## Global Constraints

- Two Grafana replicas on different nodes; one `cnpg-grafana`, one VictoriaMetrics, one VictoriaLogs; no duplicate live telemetry histories.
- Explicit `sunbeam-nfs-csi` PVCs: Grafana PostgreSQL 1Gi, metrics 20Gi, logs 50Gi. No persistent local-path, iSCSI, or new storage platform.
- Logs retained 30 days, metrics 90 days; daily backups with seven completed sets retained.
- Native Pocket ID OIDC; owner-only admission initially; no anonymous access or wildcard admission.
- Internal-only TLS routes; machine-authenticated ingestion with exact POST paths; syslog initially allows `172.31.0.8/32` only.
- Keep Gatus, Goldilocks, existing NFS configuration, unrelated files, and existing applications unchanged.
- No plaintext or placeholder secrets in active resources. No live deployment claim without credentials and actual end-to-end checks. Never force-failover a potentially live writer.
- Use isolated worktree at execution. Preserve current unrelated untracked files. Do not push without permission.

## Review Focus

1. An unassigned but valid Pocket ID identity must be denied; absent owner/client secrets must fail closed.
2. Nodes and network devices must not produce duplicate records; arbitrary producers must not reach query/snapshot/admin endpoints.
3. Interrupted backups must not count as complete or prune the last good backup; snapshot paths must not escape their database PVC.
4. Node partitions must not create competing writers; known-flushed data must survive approved restart/recovery tests.
5. Real dashboard queries, retention limits, and S3 restores must work; ready pods or existing S3 objects alone are not success.

## File Map and Stable Interfaces

- Chart sources: `clusters/home/apps/charts/helm/{victoriametrics,grafana-community,grafana,prometheus-community}.yml`.
- Backends: `clusters/home/apps/monitoring/{victoria-metrics,victoria-logs}/` with `release.yml`, `kustomization.yml`, and their ingestion routing.
- Exporters/collector: `clusters/home/apps/monitoring/{node-exporter,kube-state-metrics,alloy}/` with releases and Kustomizations; Alloy also owns `config.alloy`, its ConfigMap, and `syslog-service.yml`.
- Grafana: `clusters/home/apps/monitoring/grafana/{release.yml,ingressroute.yml,alerting-peers.yml,kustomization.yml,dashboards/}` plus `postgres/{cnpg-grafana.yml,backup.yml,kustomization.yml}`.
- Backup components: `clusters/home/apps/monitoring/observability-backups/{cronjobs.yml,configmap.yml,kustomization.yml,snapshot.py,backup.sh}`.
- Machine-auth routing: `clusters/home/apps/monitoring/observability-ingress/{middleware.yml,kustomization.yml}` plus backend IngressRoutes.
- Checks: `tests/observability/{test_manifests.py,test_snapshots.py,test_backups.py}` and `.github/workflows/observability-checks.yml`.
- Operations: `docs/observability.md`; update `docs/{monitoring,README}.md` and root `README.md` descriptions.
- Stable backend names: use `server.fullnameOverride: victoria-metrics` / `victoria-logs`; their internal HTTP ports are 8428 / 9428. Mount backend PVC data at `/storage` consistently.
- Required external Secrets (actual SOPS files only after values exist): `observability-grafana`, `observability-ingestion`, `observability-garage`. CNPG creates `cnpg-grafana-app`.

The following versions were resolved from upstream indexes on 2026-12-02 and must be verified by rendering, not assumed compatible:

| Source | Chart | Version | App |
|---|---|---|---|
| `https://victoriametrics.github.io/helm-charts/` | victoria-metrics-single | 0.52.0 | v1.157.0 |
| same | victoria-logs-single | 0.13.14 | v1.55.0 |
| `https://grafana-community.github.io/helm-charts/` | grafana | 14.7.1 | 13.3.2 |
| `https://grafana.github.io/helm-charts/` | alloy | 1.16.0 | v1.22.0 |
| `https://prometheus-community.github.io/helm-charts/` | prometheus-node-exporter | 6.0.0 | 1.13.1 |
| same | kube-state-metrics | 9.1.1 | 2.20.0 |

Pin supporting container versions at implementation after checking their release manifests. Reuse `bjw-s` app-template 5.3.0 only where a chart is actually needed; plain CronJobs are sufficient for backups.

---

### Task 1: Single-writer databases and manifest checks

**Files:** chart sources `victoriametrics.yml`; backend releases/Kustomizations; `tests/observability/test_manifests.py`.

**Interfaces:** Produces services `victoria-metrics:8428`, `victoria-logs:9428`, and one PVC per backend at `/storage`. Test helper `load_release(app: str) -> dict` reads `clusters/home/apps/monitoring/<app>/release.yml` with `yaml.safe_load`; manifest tests additionally inspect rendered resources when a render directory is supplied.

- [ ] Write failing `test_single_writer_storage_and_retention`: assert one replica each, explicit NFS 20Gi/50Gi, 90d/30d, no local-path/iSCSI or second live store, no public backend services.

```python
for app, size, retention in [('victoria-metrics', '20Gi', '90d'), ('victoria-logs', '50Gi', '30d')]:
    server = load_release(app)['spec']['values']['server']
    self.assertEqual(server['replicaCount'], 1)
    self.assertEqual(server['persistentVolume']['storageClassName'], 'sunbeam-nfs-csi')
    self.assertEqual(server['persistentVolume']['size'], size)
    self.assertEqual(server['retentionPeriod'], retention)
    self.assertEqual(server['service']['type'], 'ClusterIP')
```
- [ ] Run `python3 -m unittest discover -s tests/observability -p 'test_manifests.py' -v`; verify missing backend manifests cause failure.
- [ ] Add the source and releases. Use `server.fullnameOverride`, `server.replicaCount: 1`, `server.persistentVolume.storageClassName`, size, and explicit retention. Disable VictoriaLogs's bundled Vector. Use StatefulSets, finite resource requests/limits, probes, and conservative shutdown periods; do not disable fsync.
- [ ] Render both exact charts with their `spec.values`, run `kubectl kustomize` on both app directories, then rerun tests; expect PASS and one PVC/workload per backend.
- [ ] Commit only this task's files: `feat: add NFS-backed Victoria databases`.

### Task 2: Metrics discovery and log collection

**Files:** exporter and Alloy directories; sources `prometheus-community.yml`, `grafana.yml`; VictoriaMetrics scrape values; collection tests in `test_manifests.py`.

**Interfaces:** Consumes Task 1 services. VictoriaMetrics is the only scrape owner. Alloy sends to `http://victoria-logs.monitoring.svc.cluster.local:9428/insert/loki/api/v1/push`; collectors use node-local positions, not a copied historical store.

- [ ] Write failing `test_collection_is_node_scoped_and_least_privilege`: node exporter/Alloy are DaemonSets; node discovery is limited by actual node name; events have one cluster owner; no Alloy secret/configmap read permission; no duplicate annotation/static scrape targets.
- [ ] Add failing `test_metrics_jobs_and_exporters`: node exporter, kube-state-metrics, API server, kubelet/cAdvisor, and each observability service have intentional jobs; API TLS verifies the cluster CA via API-server proxying where direct kubelet certificates cannot be verified.
- [ ] Run the tests and verify FAIL for missing collectors/scrape configuration.
- [ ] Add exporters and enable `server.scrape.enabled` with a deliberate native scrape config, not chart defaults with `insecure_skip_verify`. Scrape API-server-proxied kubelet/cAdvisor through RBAC-limited `nodes/proxy`; do not enable unavailable scheduler/controller-manager endpoints.
- [ ] Add node-scoped Alloy config for pod files/CRI parsing, persistent and volatile journals, and clustered Kubernetes events. Expose RFC3164/RFC5424 syslog through a separate internal MetalLB Service, `externalTrafficPolicy: Local`, and `loadBalancerSourceRanges: [172.31.0.8/32]`. Override default Alloy RBAC, which otherwise includes Secrets access.
- [ ] Render all three charts, validate Alloy config using the pinned binary/container when available, build Kustomizations, and rerun tests; expect PASS. Record container-runtime availability separately from YAML validation.
- [ ] Commit: `feat: collect Kubernetes metrics and logs`.

### Task 3: Authenticated ingestion without backend API exposure

**Files:** `observability-ingress/`; each backend `ingressroute.yml`; routing tests in `test_manifests.py`; credential setup section of `docs/observability.md`.

**Interfaces:** Consumes backend names/ports from Task 1 and Secret `observability-ingestion` with a Traefik-compatible `users` htpasswd key. Creates only internal `logs-ingest.layertwo.dev` and `metrics-ingest.layertwo.dev` routes.

- [ ] Write failing `test_ingestion_allows_only_authenticated_post`: TLS/internal annotations, required BasicAuth middleware with header removal, `Method(POST)`, exact path matches, and no query/admin/snapshot/delete route.
- [ ] Run targeted tests; verify FAIL before routing exists.
- [ ] Add common middleware and backend routes. Logs allow only `/insert/loki/api/v1/push`, `/insert/jsonline`, `/insert/opentelemetry/v1/logs`; metrics allow only `/api/v1/write` and `/api/v1/import/prometheus`. Verify these exact paths against pinned server docs/binaries.
- [ ] Document secure SOPS creation of a dedicated machine credential; do not embed generated examples or default passwords into active YAML. Missing credentials intentionally prevent use of the route, not bypass authentication.
- [ ] Build Kustomizations and rerun tests; verify no broad prefix route can expose control APIs.
- [ ] Commit: `feat: add restricted telemetry ingestion routes`.

### Task 4: Two Grafana frontends and useful dashboards

**Files:** Grafana directory/PostgreSQL files; source `grafana-community.yml`; Grafana tests; credential instructions.

**Interfaces:** Consumes Task 1 services and CNPG's `cnpg-grafana-app` host/user/password keys. Requires `observability-grafana` containing actual OIDC client credentials, owner subject, shared secret key, and break-glass admin credentials. Database is `cnpg-grafana`, one instance with existing namespaced `cloudnativepg-r2` ObjectStore and unique backup server name `grafana`.

- [ ] Write failing `test_grafana_shared_state_and_owner_only_auth`: two replicas, node anti-affinity, one-instance CNPG 1Gi NFS, no Grafana data PVC, shared encryption Secret, anonymous disabled, strict owner-only OIDC role mapping, and exact callback/root URL.

```python
values = load_release('grafana')['spec']['values']
self.assertEqual(values['replicas'], 2)
self.assertFalse(values['persistence']['enabled'])
self.assertFalse(values['grafana.ini']['auth.anonymous']['enabled'])
self.assertTrue(values['grafana.ini']['auth.generic_oauth']['role_attribute_strict'])
self.assertEqual(values['grafana.ini']['server']['root_url'], 'https://grafana.layertwo.dev')
```
- [ ] Add failing `test_grafana_dashboard_contracts`: both data sources exist; initial dashboard queries use collected metric names/labels and no absent recording-rule metrics; VictoriaLogs plugin is version-pinned.
- [ ] Run targeted tests; verify FAIL before Grafana resources exist.
- [ ] Implement Grafana/CNPG/backup/IngressRoute and a one-available PDB. Use `role_attribute_strict` and an owner-subject match that rejects nonmatches; do not map every OIDC identity to Viewer. Require a securely provided owner subject and validate/escape its JMESPath representation rather than trusting arbitrary interpolation. Use native Pocket ID discovery endpoints and PKCE/token validation supported by the pinned Grafana release.
- [ ] Add alerting peer headless Service and Grafana HA notification deduplication. Disable Grafana persistence and rely on SQL for state; use the same credentials and pinned plugin on both pods.
- [ ] Provision small useful node/cluster/workload dashboards with direct queries and a VictoriaLogs exploration dashboard. Do not import a large dashboard requiring an unconfigured rule engine.
- [ ] Render/build, rerun tests, and document pending live tests: owner succeeds, unassigned valid IdP user fails, refresh and logout work, one Grafana restart leaves the other available.
- [ ] Commit: `feat: add redundant Grafana with Pocket ID`.

### Task 5: Application-consistent Garage backups

**Files:** `observability-backups/` including `snapshot.py` and `backup.sh`; `test_snapshots.py`, `test_backups.py`; backup/restore runbook.

**Interfaces:** Consumes backend PVCs mounted read-only at `/storage`, internal snapshot APIs, and Secret `observability-garage` with endpoint/region/bucket/access key/secret key. Uses distinct remote prefixes `metrics/` and `logs/`. Each job has a unique run ID, and only a successful `_SUCCESS` marker makes a set eligible for restore or retention counting. Python helper `validated_snapshot(path: str, root: pathlib.Path) -> pathlib.Path` rejects unsafe paths; its CLI `create`/`cleanup` operations exchange a JSON manifest through a shared job workspace.

- [ ] Write failing standard-library unit tests for `snapshot.py`: parse success/error API responses, select all log partitions, reject traversal/out-of-PVC/newline paths, write a complete manifest, delete only recorded snapshots, and propagate HTTP/cleanup failures.

```python
for unsafe in ['/etc/passwd', '/storage/../etc/passwd', '/storage/snapshot\nother']:
    with self.assertRaises(ValueError):
        snapshot.validated_snapshot(unsafe, Path('/storage'))
```
- [ ] Write failing subprocess tests for `backup.sh` using fake rclone executables: failure never creates `_SUCCESS` or deletes good backups; only completed sets count toward seven; retention failures are visible; matching sets of another data type are untouched.
- [ ] Run `python3 -m unittest discover -s tests/observability -v`; confirm failures before backup implementation.
- [ ] Implement a small Python snapshot helper using only stdlib and a POSIX-shell rclone upload/retention helper. No parsing JSON with grep/sed. Use VM's native `vmbackup` snapshot/create/delete support for metrics; use VictoriaLogs partition snapshots and explicit manifest validation for logs. Preserve failed snapshots for recovery with documented cleanup; never delete unsnapshotted live data.
- [ ] Add plain CronJobs with `concurrencyPolicy: Forbid`, deadlines/resources, pinned tool images and read-only data mounts. Use sequential init containers where tools differ; avoid runtime package installation or a new custom image. Metrics backup runs vmbackup before the rclone completion/retention step. Log backup runs Python snapshot creation, rclone upload/commit/retention, then Python snapshot cleanup. Use the Job label through the downward API as run ID, not unsafe shell interpolation of secret values.
- [ ] Schedule metrics/logs at different nightly times. Keep backup CronJobs suspended until real Garage credentials are provisioned and the isolated restore test is approved/completed; document that initial gate explicitly.
- [ ] Run unit tests/builds and record unexecuted live validation: snapshot creation, Garage write/read, seven-set retention, and restore into separate PVCs with recognizable queries.
- [ ] Commit: `feat: add snapshot-based observability backups`.

### Task 6: Integration, CI, secure provisioning, and handoff

**Files:** `.github/workflows/observability-checks.yml`; `docs/{observability,monitoring,README}.md`; root `README.md`; completed test fixtures only as needed.

**Interfaces:** Consumes Tasks 1–5 resource and Secret contracts. No existing service behavior is changed. CI tests public manifest structure and mocked backup behavior without decrypting secrets or requiring a cluster.

- [ ] Add CI running the unittest suite with PyYAML and document the local command. Validate every new Kustomization and rendered exact chart; inspect the combined resources for duplicate names/collections.
- [ ] Finish the operations guide: SOPS provisioning without plaintext temporary files or shell-history secrets, owner OIDC callback registration, Garage bucket/key permission scope, enabling suspended components, external agent examples, and explicit backup/restore commands.
- [ ] Document normal node-failure recovery, the prohibition on force-deleting a potentially live writer, application flush windows, NFS performance/read-only alarms, and that Garage backups share the NAS failure domain.
- [ ] Until required OIDC/owner values exist, leave the Grafana HelmRelease suspended instead of committing placeholder credentials or falling back to anonymous access. Keep the rest of the staged rollout instructions explicit. Do not start live collection on unvalidated NFS during this code-only phase.
- [ ] Run full local checks, `git diff --check`, and review each spec requirement against the files. Request an independent whole-change review and resolve material findings. Do not claim live checks passed when no kubeconfig exists.
- [ ] Commit: `docs: document and validate observability rollout`. Present changed files, passing checks, missing credentials/access, suspended components, and remaining live gates. Do not push automatically.

## Plan Self-Review

- [x] Spec coverage: storage/topology (Task 1), sources (2), trust boundaries (3/4), HA UI (4), snapshot retention/restores (5), rollout/runbooks (6).
- [x] Steps have concrete files, tests, resource values, and outputs rather than an implementation transcript.
- [x] Interfaces agree on service names, ports, mount roots, Secret names, and backup-set ownership.
- [x] Review focus mapped to tests/gates: owner denial (4), duplicate/unsafe ingestion (2/3), interrupted backups (5), writer fencing (6/live), useful dashboards and restores (4/5).
- [x] Local validation and disruptive/live tests are explicitly separate. No unknown secrets or unsupported durability claims are invented.

## Execution Choice

The user reviewed the plan and selected **Native** execution on 2026-12-02.
These manifests share service names, authentication, and backup interfaces, so
one implementer keeps the diff consistent. A fresh reviewer checks the whole
change before handoff. Live provisioning, NFS failure tests, and Garage restore
acceptance remain separate from local implementation and verification.

## Local Implementation Outcome (2026-12-02)

All six tasks are implemented in the isolated worktree. A fresh whole-change
review found discovery-label, node-proxy RBAC, NodePort, and Grafana token-mount
issues. Each was reproduced by a failing regression test and corrected in one
fix pass. The full checker passes 29 tests, six chart renders, eight
Kustomizations, native configuration validation, and local real-binary backup
restore checks. No review finding is deferred.

The manifests remain suspended as documented. Actual credentials, live NFS
recovery/performance, Garage restore acceptance, OIDC login/failover, and the
GitHub Actions run remain pending; local checks do not substitute for them.
