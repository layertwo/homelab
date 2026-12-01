# S3-backed homelab observability

**Superseded:** the user selected the smaller NFS-backed Victoria stack on
2026-12-01. See [the replacement design](2026-12-01-nfs-observability-design.md).
This document records the rejected S3-primary approach and is not an
implementation specification.

Status: draft; recent-data durability decision unresolved. Implementation must
wait for approval. Persistent `local-path` volumes are ruled out. The user
previously migrated away from iSCSI because it was unstable on these nodes;
do not reintroduce it.

## Intent and agreed direction

Provide a CloudWatch-like web UI for logs, metrics, dashboards, and ad-hoc
investigation. Support Kubernetes, node operating systems, and external log
sources. Keep historical telemetry in the existing Garage S3 service instead
of maintaining full histories on per-replica NFS volumes.

The agreed approach is Grafana, Loki, Prometheus, and Thanos, with two frontend
instances only. Frontend is interpreted as the Grafana web UI, not duplicate
telemetry backends. VictoriaLogs and VictoriaMetrics are not part of this
deployment because native S3-backed historical storage is a requirement, not
just S3 backups.

## Approaches

- **Grafana + Loki + Prometheus/Thanos (selected):** preserves Prometheus
  integrations and Kubernetes dashboards; both historical datasets live in S3.
  Requires Thanos components and some local recent-data storage.
- **Grafana + Loki + Mimir:** also supports S3-backed metrics, but introduces a
  different metrics service and a more involved HA design. Mimir's preferred
  architecture uses Kafka; its classic architecture is still available. Not
  selected for this small cluster.
- **Victoria backends:** attractive for simple filesystem-backed deployments
  and log analysis, but do not meet the selected primary-storage requirement.

## Initial scope and explicit defaults

These are proposed implementation defaults, not previously specified user
requirements:

- Deploy into the existing `monitoring` namespace through Flux.
- Grafana at `https://grafana.layertwo.dev`, internal Traefik only, with Pocket ID
  login. No anonymous dashboard access.
- Two Grafana instances on different nodes, sharing the same database and
  encryption secret. One Prometheus instance, one Loki instance, and one of
  each required Thanos component. Frontend redundancy only; no claim of
  end-to-end high availability or replicated telemetry history.
- Retain logs for 30 days and full-resolution historical metrics for 90 days.
  Keep Prometheus's recent data for 6 hours, also constrained by disk space.
- Collect pod stdout/stderr, K3S host journals, and Kubernetes events. Show
  Kubernetes/node resource metrics and observability-system health.
- Provide authenticated HTTPS ingestion for external producers, accepting
  Loki push JSON and OTLP/HTTP logs. Provide LAN-only syslog intake with an
  explicit source-IP allowlist. Other file/system sources use agents outside
  the cluster, documented but not installed by this repository change.
- Keep Gatus and Goldilocks; do not replace existing checks or applications.
- Make dashboard creation and Grafana-managed alerting available. Do not add
  custom alerts, notification integrations, or a second alerting system.

## Architecture

```text
Kubernetes pods / host journals / events -> Alloy -> Loki -> Garage logs bucket
External syslog -------------------------> Alloy --^
External Loki JSON / OTLP-HTTP -> authenticated HTTPS -> Loki

Kubernetes and application exporters -> Prometheus -> Thanos sidecar
                                                       |
                                                       v
                                                Garage metrics bucket
                                                       |
                                                       v
                                                Thanos Store Gateway

Grafana -> Loki
Grafana -> Thanos Query -> Prometheus sidecar (recent data)
                       -> Store Gateway (historical data)
Thanos Compactor -> metrics bucket (compaction and retention)
```

### Grafana and metrics collection

Use maintained upstream charts for Grafana and `kube-prometheus-stack`.
Disable the latter's bundled Grafana and Alertmanager to avoid duplicates;
retain the exporters, useful recording rules, and Kubernetes dashboards.
Do not configure scrape targets for K3S control-plane components that are not
actually exposed. Add monitoring of Loki, Alloy, and Thanos where supported.

Use a dedicated one-instance CloudNativePG cluster, `cnpg-grafana`, for
Grafana settings. Its small configuration database may use `sunbeam-nfs-csi`;
this is not telemetry history. Reuse the existing namespaced
`cloudnativepg-r2` ObjectStore and encryption secret, with a unique `serverName`
and daily ScheduledBackup. Do not create another copy of those credentials or
alter Gatus's database. Provision data sources and initial dashboards from Git.
Install plugins at image/startup provisioning time, not through manual UI work.

Register a dedicated Pocket ID client. Default authenticated users to Viewer;
admin access must be explicit. Keep a generated, SOPS-encrypted break-glass
admin credential. No permissive anonymous or fallback authentication if OIDC
configuration is absent.

Run both Grafana replicas behind the same Kubernetes Service and internal
Traefik route, with required pod anti-affinity across nodes. Both use the same
SOPS-protected Grafana encryption secret, database, OIDC settings, plugins, and
provisioned data sources/dashboards. Do not share a SQLite file or a Grafana
data PVC. Configure Grafana Alerting HA peers using a headless service so
future user-created alerts do not produce duplicate notifications; both
replicas may evaluate rules. A disconnected live-tail session can reconnect
rather than introducing Redis solely for frontend failover.

### Loki and collection

Use a single monolithic Loki with TSDB index/schema and Garage object storage.
Disable unnecessary distributed-mode replicas, bundled object stores, canaries,
and large cache deployments. Persist the WAL locally; use bounded local caches.
Enable compactor retention and its required deletion-marker storage. Do not
use S3 bucket lifecycle deletion as a substitute for Loki retention.

Use Grafana Alloy as a DaemonSet on all four K3S nodes, including control-plane
nodes. Collection must be node-scoped to prevent duplicate pod/journal logs.
Mount only necessary host log/journal paths read-only. Persist collector
positions as appropriate. Kubernetes event collection must use the supported
single-watcher/clustering mechanism; do not collect every event four times.
Use stable labels such as cluster, namespace, service, node, and source type.
Keep request IDs, user IDs, IPs, and other unbounded values out of index labels.

Expose Loki's push and OTLP log endpoints through a dedicated internal HTTPS
IngressRoute (`logs-ingest.layertwo.dev`) with an ingestion credential protected
by Traefik BasicAuth. Restrict paths to ingestion; do not expose Loki queries,
administration, or delete APIs through this route. Human OIDC must not be
required for agents. Store the ingestion credential only in SOPS secrets.

An internal-pool MetalLB service exposes Alloy's syslog listener(s). Preserve
source addresses and enforce allowed source IPs; initially allow only the
known TrueNAS host `172.31.0.8/32`. Document expansion of that allowlist for
other devices. Do not expose unauthenticated syslog to the Internet. Verify
supported RFC3164/RFC5424 formats against the chosen Alloy release. External
device forwarding itself is a documented rollout step, not a host mutation.

### Prometheus and Thanos

Prometheus must not use `local-path`, iSCSI, or the default NFS storage class.
No approved persistent-storage option remains for its recent TSDB/WAL data.
Before implementation, agree either to disposable recent-data storage and its
explicit data-loss window, or to an architecture/requirement change that
provides supported durability. Do not silently make this trade-off. Uploaded
history remains queryable from S3 through Thanos regardless of this decision.
Enable a Thanos sidecar that uploads completed two-hour blocks to Garage. Disable
Prometheus block compaction as required by Thanos and retain enough recent
blocks for interrupted uploads (6-hour starting retention, disk-size bounded).

Deploy Thanos Query, Store Gateway, and a singleton Compactor using the existing
`bjw-s` app-template chart and pinned upstream images. Grafana's metrics data
source targets Query, not Prometheus directly, so history is queried from S3.
Store Gateway caches are disposable; Compactor needs local working space.
Set explicit 90-day retention and disable downsampling initially, avoiding
additional stored resolutions. Never run overlapping compactors for the same
bucket and shard.

### S3 and storage boundaries

Create separate Garage buckets `homelab-loki` and `homelab-thanos`, and separate
application keys limited to their respective buckets. The applications need
read, list, write, and delete operations for normal retention/compaction, but
not bucket ownership or Garage administration. Do not reuse Nextcloud keys.

Use `https://s3.layertwo.dev`, region `garage`, path-style addressing, and normal
TLS verification. Test connectivity from the cluster before rollout. Configure
supported S3 client settings for the selected application releases. Validate
Garage's installed version and `consistent` mode, range reads, listing,
multipart upload, and deletion/compaction behavior; advertised S3 compatibility
alone is not an acceptance test.

S3 is authoritative for uploaded history, not an instantaneous destination for
every sample. Durable WAL/recent blocks would protect data before upload, but
neither `local-path` nor iSCSI is acceptable. Disposable buffers would let
single writers restart on another node without persistent-volume attachment;
the cost is losing not-yet-uploaded data. For Prometheus/Thanos this can include
the current two-hour block, and longer when uploads fail. Loki can lose logs
not yet flushed to S3. Neither this loss window nor replicated ingestion
buffers have been approved. Resolve the trade-off before choosing volumes.

Thanos Compactor may use bounded disposable working space (starting at 20Gi),
as may Store Gateway caches; this is temporary node-local data, not persistent
node-bound storage or the sole copy of uploaded history. These budgets are
not measured capacity guarantees. Stop and report insufficient capacity rather
than silently using NFS, `local-path`, iSCSI, or ephemeral storage for data
whose durability has been promised.

Garage's own replication is independent of application replicas. Garage and
the small Grafana database currently depend on TrueNAS, so multiple application
replicas would not remove that failure domain. This work does not change Garage
replication, add another storage platform, or promise disaster recovery for
telemetry history. SOPS secrets and Grafana DB backups follow existing policy.

## Repository scope

- Add app directories beneath `clusters/home/apps/monitoring/` for Grafana
  (including its database), Prometheus, Loki, Alloy, and Thanos, following
  existing HelmRelease/Kustomize conventions.
- Add the required maintained chart sources beneath
  `clusters/home/apps/charts/helm/`; reuse `bjw-s` for Thanos.
- Provision ingress, source-restricted syslog service, secrets, Grafana data
  sources, and dashboards with those applications. No public telemetry APIs.
- Update `docs/monitoring.md` with operations, retention, ingestion examples,
  storage boundaries, credentials setup, and failure/recovery behavior. Update
  the root overview only where its monitoring description becomes outdated.
- Preserve unrelated untracked files and current applications. The existing
  NFS storage configuration stays untouched. Do not add an iSCSI driver or
  reconfigure the nodes/TrueNAS for iSCSI. No unrelated routing or
  identity-provider reconfiguration.

## Validation and rollout

1. Pin supported chart/image versions and inspect their actual schemas before
   writing values. Render charts and build every affected Kustomization.
2. Check rendered resources for accidental NFS telemetry PVCs, duplicate
   components, plaintext secrets, anonymous/public access, wildcard syslog
   sources, and missing retention/WAL configuration. Add a small repeatable
   configuration assertion test for these non-trivial security/storage choices.
3. Provision external buckets/keys and the Pocket ID client. Encrypt real
   credentials with SOPS; no placeholder or plaintext secrets in active Flux
   resources. These prerequisites must be fulfilled before deployment.
4. Verify live node disk capacity, Garage semantics, TLS, and ingestion network
   restrictions. Reconcile only after approval and required access is available.
5. Confirm all HelmReleases and workloads become ready. Log in through Pocket
   ID and verify Viewer/admin behavior and disabled anonymous access.
6. Send recognizable pod, journal, syslog, Loki JSON, and OTLP test records;
   query them in Grafana. Confirm unauthorized ingestion is denied and each
   record is not multiplied by the number of nodes.
7. Confirm Prometheus targets and dashboards, S3 metric block upload, and Store
   Gateway queries for uploaded data (distinguishing them from recent sidecar
   queries). Verify Loki objects and retention/compaction configuration.
8. Test ordinary pod restarts without losing uploaded history. Test the agreed
   recent-data durability and recovery behavior during node failure; document
   the pause/loss window and that TrueNAS failure is not covered.

Local preparation is possible now. The current shell has Helm and kubectl but
no working Kubernetes configuration (`kubectl` attempts localhost:8080), and no
Garage/Pocket ID provisioning access has been established. Do not claim live
deployment or end-to-end verification until those checks actually run.

## Decisions left to the implementer

Exact maintained chart versions, resource requests/limits, dashboard imports,
secret key names, and internal service names may follow upstream and repository
conventions. Confirm available disk space and ingress/client compatibility
before rollout. Bring back a decision only if a compatibility finding changes
the architecture, security boundary, or data-loss behavior above.

## Workflow checklist

- [x] Explore repository and compare approaches.
- [x] User selects S3-backed Grafana/Loki/Prometheus/Thanos approach.
- [x] Write proposed design and explicit defaults.
- [ ] Resolve recent-data durability, then recheck the revised design. The
  earlier frontend design review found no blocking questions; capacity,
  Garage compatibility, credentials, and network checks remain explicit
  rollout gates.
- [ ] User approves this design.
- [ ] Write implementation plan; then implement and verify.
