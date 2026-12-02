# NFS-backed homelab observability

Status: approved by the user on 2026-12-02 ("ok, go build it"). Implementation
is authorized; live rollout remains subject to the access, credential, and
validation gates below. Hard-node-failure tests require separate approval.

Replaces [the S3-primary proposal](2026-12-01-s3-observability-design.md).
The [OpenObserve investigation](../../research/2026-12-01-openobserve-feasibility.md)
records why that alternative was not selected.

## Goal and constraints

Provide a CloudWatch-like place to explore logs, metrics, and dashboards from
Kubernetes, its hosts, and external systems. Reuse the existing K3S, Flux,
Traefik, Pocket ID, CloudNativePG, TrueNAS NFS, and Garage infrastructure.

The user wants redundant frontends without a full historical dataset per
replica. Persistent `local-path` storage is not acceptable. Do not reintroduce
iSCSI, which was previously unstable on these nodes. The selected compromise
is **NFS for live telemetry and Garage S3 for backups**, not primary storage.

This provides redundant UI access and recoverable single-writer backends,
not uninterrupted ingestion, a zero-data-loss guarantee, or protection from
TrueNAS failure. Leave Gatus and Goldilocks in place.

## Approaches considered

- **Grafana + VictoriaMetrics + VictoriaLogs on NFS (selected):** one metrics
  database, one logs database, native Grafana OIDC, no node-bound persistent
  volumes. Uses existing infrastructure and avoids duplicate live histories.
  Gives up S3-primary telemetry and continuous backend availability.
- **Grafana + Prometheus/Thanos + Loki:** supports S3 history, but Prometheus
  explicitly does not support NFS for its database. The available alternatives
  were rejected local-path/iSCSI or disposable recent data. Not selected.
- **OpenObserve + PostgreSQL + S3:** integrated UI and object storage, but OSS
  lacks native OIDC, published Enterprise terms exclude personal/household use,
  and NFS-only durability was not established. Cluster-mode NATS also advises
  against NFS. Not selected; do not add it alongside this stack.

## Components and storage

| Component | Replicas | Persistent state |
|---|---:|---|
| Grafana | 2, on different nodes | Shared PostgreSQL; no Grafana data PVC |
| `cnpg-grafana` | 1 database instance | 1Gi `sunbeam-nfs-csi` PVC |
| VictoriaMetrics single-node | 1 | 20Gi `sunbeam-nfs-csi` PVC |
| VictoriaLogs single-node | 1 | 50Gi `sunbeam-nfs-csi` PVC |
| Alloy log collector | One per K3S node | Host log positions as needed; no historical database |
| Node exporter | One per K3S node | None |
| kube-state-metrics | 1 | None |
| Backup jobs | Non-overlapping scheduled runs | Read application snapshots; write Garage backups |

These capacities are proposed starting budgets, not measured requirements.
Set explicit storage classes and resource requests/limits. Verify NAS capacity,
quota reporting, workload size, and actual NFS performance before deployment.
The existing StorageClass supports expansion; do not preallocate excess space
or configure a new storage driver. Two distinct telemetry PVCs contain
different datasets, not replicated histories. Backups are intentional recovery
copies, not additional running databases.

Use maintained upstream charts with pinned versions. Prefer VictoriaMetrics's
single-node chart with its native Prometheus-compatible scraping, plus standard
exporter charts, over installing an entire operator/cluster stack. Grafana and
VictoriaLogs use their maintained charts. Reuse existing chart sources where
possible; add only the sources actually needed.

No Prometheus server, Thanos, Mimir, NATS, distributed Victoria cluster,
standby telemetry database, or extra object store is needed.

## Data flow and user experience

```text
Kubernetes/host/application metrics -> VictoriaMetrics -> one metrics NFS PVC
Pod logs / host journals / events -> Alloy -> VictoriaLogs -> one logs NFS PVC
External producers -> authenticated ingestion / restricted syslog --^

Browser -> internal Traefik -> Grafana A or B -> VictoriaMetrics
                                           -> VictoriaLogs
                         \-> shared cnpg-grafana database

Application-consistent snapshots -> daily backup jobs -> Garage S3
```

Grafana is the normal user entry point at `https://grafana.layertwo.dev`.
Provision its Prometheus-compatible VictoriaMetrics data source, the official
VictoriaLogs data-source plugin, and initial Kubernetes/node dashboards from
Git. Both replicas have the same pinned plugins and provisioning. Select
dashboards whose queries work with the configured scrape labels and recording
rules; do not import dashboards that depend on absent rule evaluators.

Initial collection covers node and Kubernetes resource metrics, the
observability components themselves, pod stdout/stderr, node journals, and
Kubernetes events. No automatic discovery of arbitrary external machines or
credentials is promised; document forwarding/agent installation for them.

## Authentication and network boundaries

- Use Grafana's native Generic OAuth/OIDC with a dedicated Pocket ID client
  at `https://idp.layertwo.dev`. Disable anonymous access. Initially admit only
  the owner's explicitly identified account, with Admin access. Do not grant
  access to every Pocket ID user or to an entire email domain. Additional
  explicitly allowlisted users may receive Viewer access later. Enforce
  admission through client assignment and Grafana's strict role/group mapping,
  denying unmatched users rather than assigning them a default role. Confirm
  the owner's identity and actual provider claims during secure provisioning;
  do not guess account identifiers or group names. Viewers can query the
  telemetry data sources, so viewer admission is a sensitive access grant.
- Store the client secret, a shared Grafana encryption key, and a break-glass
  administrator credential as SOPS secrets. Both replicas use identical
  encryption/auth settings and the same database. Missing OIDC configuration
  must not enable an anonymous fallback.
- Expose only Grafana through internal Traefik with TLS. Do not publish
  VictoriaMetrics/VictoriaLogs query, snapshot, delete, or admin endpoints.
  Configure Grafana as the shared access boundary to those cluster services.
- Provide internal, TLS-protected ingestion for external producers using
  separate machine credentials, not human OIDC. At
  `logs-ingest.layertwo.dev`, allow only the documented POST ingestion paths
  required for Loki push JSON, OTLP/HTTP logs, and JSON-line logs. At
  `metrics-ingest.layertwo.dev`, allow only the selected remote-write/import
  paths. All other paths/methods are denied. Keep raw storage APIs unexposed.
- Use an internal-pool MetalLB service for syslog, with source addresses
  preserved and an enforced source-IP allowlist. Initially allow only the
  known TrueNAS source `172.31.0.8/32`; document how to add other devices.
  Verify RFC3164/RFC5424 support and malformed-message handling. Never expose
  unauthenticated syslog to the Internet.

## Collection without duplicate data

Use exactly one VictoriaMetrics scrape owner with Kubernetes discovery and
the least RBAC necessary. Exporters expose metrics; they do not each retain
another copy of history. Do not enable duplicate scrape jobs for the same
targets. Discover only K3S control-plane endpoints actually exposed by this
cluster, rather than shipping permanently broken kubeadm defaults.

Run Alloy on all four K3S nodes, tolerating control-plane taints. Scope pod and
journal collection to the local node; mount host log paths read-only. Use
Alloy's supported clustering/single-owner mechanism for Kubernetes events so
four collectors do not send four copies. Ensure collector positions survive
ordinary collector restarts without introducing another telemetry database.
Document any finite buffering/retry limit; do not promise unlimited replay
after node loss or log rotation.

Send logs through a supported VictoriaLogs ingestion API. Preserve timestamps,
host/node, namespace, workload/container, and source type. Use stable stream
fields; keep per-request identifiers as ordinary searchable fields. Do not
enable extra application debug logging or collect secret objects.

## Frontend redundancy and single-writer recovery

Two Grafana pods run behind one Service with required node anti-affinity.
Use a disruption budget permitting one to remain during planned maintenance.
Configure Grafana Alerting's built-in HA peer discovery/deduplication so future
user-created rules do not double-notify. Both replicas may evaluate rules;
do not add an external alerting stack solely for this. Live-tail sessions can
reconnect after a frontend dies; no Redis is required for the initial scope.

The database and telemetry backends remain single-instance. Each stateful
backend has its own PVC and one writer; never mount one live database
directory into two active backend processes. An NFS RWX/RWO claim is not an
exclusive-writer fence. StatefulSet identity and `replicas: 1` are not reasons
to force-delete a potentially live old writer during a network partition.

On a confirmed node crash, retain and remount the same PVC and restart the
backend on a healthy node. This interrupts that backend's collection/query
service. During an ambiguous partition, stop/fence the old writer before
forcing replacement. Document this conservative recovery procedure rather
than automating unsafe eviction or changing cluster-wide timeout settings.

NFS durability depends on application flush behavior, hard-mount semantics,
TrueNAS stable writes, and the network. Do not disable fsync/durability checks.
Record configured application flush intervals and measure actual loss/replay
behavior; acknowledgments are not assumed to mean every sample is already
durable. TrueNAS loss interrupts both live storage and Garage access.

VictoriaMetrics documents NFS support. VictoriaLogs documents NFS query
tuning, but this investigation has not established an explicit upstream
crash-durability guarantee for live NFS storage. The implementation decision
is a best-effort homelab deployment gated by controlled tests, not a claim of
vendor-certified NFS durability. Upstream confirmation is welcome but not a
mandatory prerequisite for the experiment. Recovery must preserve known
flushed records and produce no corruption; loss may not exceed the declared,
configured pre-flush buffering window. If those conditions cannot be
demonstrated, stop before normal rollout and report the limitation rather
than silently changing the storage or accepting a larger loss window.

## Retention and backups

Proposed defaults: **30 days of logs, 90 days of metrics, daily backups, seven
completed daily backup sets**. Apply retention in the databases. Budget for
compaction and snapshot space; keep headroom and monitor full/readonly states.

- Metrics: use VictoriaMetrics's supported snapshot API and `vmbackup` to
  upload application-consistent data to Garage, not a live-directory copy.
- Logs: use VictoriaLogs's supported partition snapshots and upload a complete
  snapshot set with an S3-capable tool such as rclone. A snapshot-set manifest
  or completion marker distinguishes successful backups from partial uploads.
- Backup jobs may read immutable snapshots through read-only mounts of the
  respective NFS PVCs; they are not second database writers. Prevent overlapping
  runs, clean up snapshots after successful upload, report failures, and prune
  only completed old backups after a newer backup has succeeded.
- Use a dedicated Garage backup bucket and key, separate from Nextcloud.
  Use `https://s3.layertwo.dev`, region `garage`, path-style addressing, and
  verified TLS. Keep credentials SOPS-encrypted. No plaintext secrets or
  placeholder credentials in active Flux resources.
- Back up `cnpg-grafana` using the existing `monitoring/cloudnativepg-r2`
  ObjectStore, a unique server name, and a daily ScheduledBackup. Reuse the
  existing namespaced R2 secret rather than copying or modifying it.

Garage and live NFS both depend on TrueNAS. These telemetry backups protect
against logical deletion/corruption, not loss of the whole NAS. Independent
off-site telemetry backup is outside the initial scope. Perform a real restore
test into separate temporary PVCs before declaring the backup path verified.

## Repository scope

Implementation will add application manifests beneath
`clusters/home/apps/monitoring/` for Grafana (including `cnpg-grafana`),
VictoriaMetrics, VictoriaLogs, collectors/exporters, and backup jobs. Add the
necessary sources beneath `clusters/home/apps/charts/helm/`; follow existing
HelmRelease, SOPS, IngressRoute, and Kustomize conventions.

Update `docs/monitoring.md`, the relevant overview/index descriptions, and a
short ingestion/backup/recovery runbook. Include the NFS-primary/S3-backup
distinction, authentication boundaries, and failure limitations. No unrelated
application changes, storage-class modifications, node reconfiguration, or
new public endpoints. Preserve unrelated untracked files.

The original request was documentation-only. Approval on 2026-12-02 authorizes
implementation of these manifests; it does not waive the credential and live
validation gates or authorize disruptive node-failure tests.

## Verification and rollout gates

1. Inspect the selected chart/image versions and rendered configuration. Add
   small repeatable assertions covering replicas, explicit NFS classes, no
   telemetry-archive replicas, disabled anonymous access, restricted ingestion,
   retention, and required snapshot/backup settings.
2. Render charts and build affected Kustomizations. Validate the Alloy and
   native scrape configurations. Check generated resources for duplicate
   scrape/event collection and exposed backend admin APIs.
3. Obtain working kubeconfig, Pocket ID client details, and dedicated Garage
   backup credentials. Verify actual NAS capacity, NFS host access, TLS, and
   Garage operations without revealing secrets. No live rollout until these
   prerequisites are met and the implementation is approved.
4. Verify Grafana login/authorization, both frontend pods on separate nodes,
   meaningful metrics dashboards, and searchable pod/journal/event logs.
   Confirm owner login works and an otherwise valid, unassigned Pocket ID
   account is denied. Send synthetic external syslog/HTTP records and reject
   unauthorized senders.
5. Restart a Grafana frontend and confirm the other serves requests. At an
   explicitly approved maintenance time, stop a stateful writer, reschedule
   it with its retained PVC, and verify recovery with identifiable data.
   Any hard-node-failure test requires separate approval and safe fencing.
6. Test NFS interruption/recovery, buffer limits, and observed recent-data loss
   without assuming a zero-loss result. Measure enough representative load to
   decide whether the chosen NFS-backed configuration is acceptable; report a
   failed validation rather than silently switching storage or weakening safety.
   Compare sequence-tagged records against the declared flush boundary: all
   known flushed records must recover, the store must remain readable without
   repair, and any missing recent records must fit the buffering window.
7. Complete a backup and restore into isolated PVCs. Query the restored data,
   check cleanup/retention, and distinguish this from merely seeing S3 objects.

The session currently has Helm and kubectl but no working Kubernetes context;
Garage and Pocket ID administrative access has not been established. Local
manifest validation and later live results must be reported separately.

## Implementation references

- [VictoriaMetrics single-node operation, scraping, storage, and snapshots](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/)
- [VictoriaMetrics backup and restore tooling](https://docs.victoriametrics.com/victoriametrics/vmbackup/)
- [VictoriaLogs storage and snapshot backup](https://docs.victoriametrics.com/victorialogs/)
- [VictoriaLogs query tuning, including high-latency NFS storage](https://docs.victoriametrics.com/victorialogs/logsql/)
- [Grafana active-active frontends with a shared SQL database](https://grafana.com/docs/grafana/latest/setup-grafana/set-up-for-high-availability/)
- [Grafana Generic OAuth/OIDC](https://grafana.com/docs/grafana/latest/setup-grafana/configure-access/configure-authentication/generic-oauth/)
- Existing repository patterns: `clusters/home/apps/monitoring/gatus/postgres/`,
  `clusters/home/apps/monitoring/goldilocks/ingressroute.yml`, and
  `clusters/home/apps/cloud/garage/README.md`.

## Implementation discretion and approval

The implementer may select compatible pinned chart versions, modest resource
requests, exact Service/Secret names, and suitable initial dashboards. Keep
the component count small and use existing features instead of wrappers.
Changes to storage, replica ownership, data-loss behavior, authentication, or
the agreed retention/backup defaults require an explicit update to this design.

- [x] User selected the NFS-backed Victoria architecture and storage compromise.
- [x] Draft includes concrete defaults, scope, and failure limitations.
- [x] Independent builder check; clarified owner-only initial admission and
  validation-gated, best-effort VictoriaLogs NFS acceptance.
- [x] User approves the detailed design (2026-12-02).
- [x] Write the implementation plan and implement the staged manifests; local
  checks pass, while live provisioning and acceptance remain pending.
