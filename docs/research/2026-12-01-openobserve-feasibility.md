# OpenObserve feasibility for this homelab

Research date: 2026-12-01. Status: source/documentation investigation complete;
runtime validation not performed. No deployment is approved by this document.
The existing observability design remains a draft.

## Constraints

- Logs and metrics in Garage S3 as primary historical storage.
- Existing PostgreSQL/CloudNativePG and TrueNAS NFS may be reused.
- No persistent `local-path` volumes; no return to iSCSI.
- No duplicate full telemetry datasets; redundant stateless frontends are
  desirable. Single-writer failover must not silently discard pending data.
- Pocket ID is the existing OIDC identity provider.
- No working Kubernetes configuration or Garage credentials are available in
  the current session. This is source/documentation research, not a live test.

## Version boundary

The GitHub latest-release API identifies **OpenObserve v1.2.0**, published
2026-11-24, as the current stable release. Behavioral findings should cite
that tag (commit `511456cd4a3169fc131b18ff3d8f59206df0ec5a`) rather than
unversioned documentation alone.

The Helm repository at commit
`7d5c5c9b30e989ac483a8adbde61db382d300e0c` identifies chart **1.1.12** with app
and image defaults **v1.1.2**. This is not the same version as the current
server release. Chart defaults cannot be treated as a tested v1.2.0 deployment.

Sources:

- <https://github.com/openobserve/openobserve/releases/tag/v1.2.0>
- <https://github.com/openobserve/openobserve-helm-chart/blob/7d5c5c9b30e989ac483a8adbde61db382d300e0c/charts/openobserve/Chart.yaml>
- <https://github.com/openobserve/openobserve-helm-chart/blob/7d5c5c9b30e989ac483a8adbde61db382d300e0c/charts/openobserve/values.yaml>

## Recommendation

Do not adopt OpenObserve merely to solve the currently stated combination of
Pocket ID login, NFS-only durable working storage, S3-primary history, and
node-failure recovery without duplicate historical datasets.

- **S3:** encouraging source compatibility and a real Garage integration
  example, but not validated against this installation.
- **SSO:** native OIDC is absent from OSS. Enterprise supports it through Dex,
  but the published Enterprise agreement excludes personal/household use.
  Obtain suitable written permission rather than assuming the free tier
  covers this homelab.
- **NFS:** the ingestion WAL can plausibly run as one writer on NFS, but no
  upstream durability guarantee was established. Metrics acknowledgments do
  not force a WAL sync. Cluster mode also introduces file-backed NATS state,
  for which upstream specifically advises against NFS.

This is not a claim that OpenObserve is generally unreliable or cannot run
on this homelab. It is a finding that it is **not a demonstrated solution to
these specific requirements without additional trade-offs**. A live trial
would be experimental, not verification of a supported configuration.

## SSO / OIDC: Enterprise-only, not solved by forwardAuth

OpenObserve OSS does not provide the native OIDC callback/refresh routes.
The stable source compiles those routes only with the `enterprise` feature;
the non-Enterprise bearer validator returns `Unauthorized("Not Supported")`.
The OSS authentication extractor reads its own cookies or `Authorization`,
not trusted identity headers from an OIDC proxy.

An ordinary oauth2-proxy or Traefik forwardAuth integration therefore creates
an additional perimeter login but does not create an OpenObserve login or
propagate each Pocket ID identity into the application. Injecting credentials
for a shared application account is not a native SSO substitute and is not
recommended here.

The documented Enterprise route is:

```text
Browser -> OpenObserve Enterprise -> Dex -> Pocket ID (generic OIDC connector)
```

Register Dex's callback with Pocket ID, and OpenObserve's separate callback
with Dex. Generic OIDC makes this technically plausible; no Pocket ID-specific
OpenObserve test was found. Enterprise's underlying Dex integration is private,
so source verification cannot cover that implementation fully.

The official licensing guide advertises a free Enterprise allowance of
50 GB/day with no license-key request required. However, the published
Enterprise License Agreement, last updated 2026-09-05, says **B2B LICENSE ONLY**
and expressly excludes personal, family, or household use. It grants the free
tier for internal business operations and requires usage telemetry. For a
personal homelab, seek written vendor confirmation/permission. This is a
reading of published terms, not legal advice.

Two routers can share application/session metadata via PostgreSQL and NATS.
Stable public Enterprise callback/session code stores session records in SQL,
which supports the intended non-sticky multi-router arrangement. Token refresh,
logout/relogin, and failover still need a real test. Preserve any configured
master encryption key across relevant replicas and backups; it is not an OSS
SSO switch. Do not assume all session secrets are encrypted by that key.

In OSS, the native-login cookie embeds a Basic credential in a base64-encoded
structure. Base64 is not encryption: use verified HTTPS and secure-cookie
settings. This is another reason not to invent a credential-substituting proxy
as an unreviewed shortcut.

Sources:

- <https://openobserve.ai/docs/user-guide/account-administration/identity-and-access-management/sso/>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/api/common/src/auth/token.rs#L269-L275>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/core/src/auth.rs#L511-L550>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/api/http/src/handler/http/router/mod.rs#L1199-L1224>
- <https://github.com/openobserve/openobserve/issues/2575>
- <https://openobserve.ai/docs/enterprise-setup/license-and-pricing/>
- <https://openobserve.ai/legal/enterprise-license/>
- <https://dexidp.io/docs/connectors/oidc/>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/db/src/session.rs#L71-L217>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/api/management/src/request/users/mod.rs#L795-L817>
- <https://github.com/openobserve/openobserve/issues/10853>

## Additional finding: NATS is a separate NFS concern

Cluster mode requires NATS in v1.2.0. Config validation rejects other cluster
coordinators; PostgreSQL is not a replacement for NATS coordination.

OpenObserve creates NATS JetStream KV buckets with `num_replicas` and `history`
but leaves their storage type at the client's default. The pinned
`async-nats` 0.47.0 client defaults to **file storage**. Changing
`ZO_NATS_EVENT_STORAGE` to `memory` concerns event streams; it does not change
this KV-bucket construction into memory-only coordination.

The current chart enables a three-node NATS cluster and 20Gi file-store PVCs
by default. NATS's own documentation says to avoid NAS/NFS for JetStream and
not to share a storage directory between active servers. Thus an all-default
chart install using this homelab's default NFS StorageClass is not a supported
solution to the user's storage constraints.

This does not prove every custom NATS arrangement impossible. It establishes
that a memory-only or otherwise altered coordinator cannot be advertised as
a supported, durable solution without further evidence and recovery testing.

Sources:

- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/config/src/config.rs#L4575-L4591>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/infra/src/db/nats.rs#L807-L835>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/config/src/config.rs#L3590-L3658>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/Cargo.lock>
- <https://docs.rs/async-nats/0.47.0/async_nats/jetstream/stream/enum.StorageType.html>
- <https://docs.nats.io/running-a-nats-service/configuration>

## Ingestion WAL and NFS: experimental, not proven-safe failover

The ingestion WAL uses ordinary append-like writes through
`std::io::BufWriter<File>`, with compressed entries and checksums. It is not
RocksDB, SQLite, or a memory-mapped database. This removes some common reasons
for rejecting NFS, but does not establish correct crash recovery on NFS.

### Acknowledgment does not uniformly mean durable

- Application defaults disable WAL fsync; the inspected chart overrides this
  to enabled and leaves asynchronous write queues disabled.
- Normal log ingestion passes `!wal_fsync_disabled` to the writer. With syncing
  enabled and queues disabled, it flushes the userspace buffer and calls
  `File::sync_data()` before returning.
- **The shared metrics ingestion path explicitly sets `fsync = false`.**
  Its callers include OTLP, Prometheus remote-write, and JSON metrics. Merely
  setting `ZO_WAL_FSYNC_DISABLED=false` does not change that path.
- Consequently, acknowledged trailing metrics can remain in userspace, not
  just OS/NFS caches. A process kill can lose them before rotation/flush.
- Enabling asynchronous WAL queues weakens acknowledgment further: a request
  can return after enqueueing rather than after writing/syncing.

The 2-second persistence/push scan defaults are not 2-second durability
guarantees. They do not automatically flush every currently active WAL buffer.
Do not promise zero loss of acknowledged metrics or bounded 2-second loss.

### File handoff is more than an append log

WAL recovery involves temporary Parquet/pack files, a `.lock` recovery marker,
WAL deletion, and renames. The observed ordinary-log handoff does not explicitly
sync all temporary files, the recovery marker, and parent directories before
deleting the WAL. This is not a complete file/directory crash-consistency
ordering guarantee. It is not a reproduced corruption incident either; actual
behavior requires fault injection on the intended client/server filesystem.

### Separate local caches from the durable WAL

Even with PostgreSQL metadata, OpenObserve instantiates a **local SQLite
file-list cache** using SQLite WAL mode. It is disposable in cluster mode,
but SQLite WAL is not appropriate on NFS. Therefore:

- `ZO_DATA_DB_DIR` must be pod-private ephemeral local storage.
- Query caches and temporary Tantivy/mmap scratch should also be disposable
  and pod-private.
- If experimentally using NFS, persist only the full ingestion WAL subtree
  (`ZO_DATA_WAL_DIR`), not the entire `/data` directory.

This does not require a `local-path` PVC, but does require ordinary ephemeral
local working files. PostgreSQL does not make the process entirely diskless.

### Node failover needs single-writer fencing

Startup can replay a previous process's WAL using the same PVC and paths;
files are not owned by a permanent node UUID. Keep the full subtree, absolute
paths, and synchronized clocks. Replay is asynchronous, so ready/healthy does
not prove that recovered recent data is already queryable.

There is no interprocess exclusive-writer lock on the WAL tree. The `.lock`
files are recovery markers, not fencing. `replicas: 1`, StatefulSet identity,
an RWX/RWO NFS claim, or a Kubernetes Lease alone do not prevent a partitioned
old node from writing while a forced replacement starts. Confirm or enforce
that the old writer is stopped before moving the ingester. Do not force-delete
its pod based solely on `NotReady`.

During ingester downtime, S3 history may still be queried, but unuploaded
recent data cannot. The inspected PromQL path returns no WAL records and no
warning when there are no online ingesters; incomplete recent results are not
guaranteed to be rejected or clearly marked partial.

### Support status and necessary trial

An upstream NFS-corruption discussion recommends PostgreSQL instead of SQLite
metadata. That is not certification of ingestion WAL on NFS. No explicit
upstream support guarantee or WAL-specific blanket prohibition was found.
The defensible label is **experimental single-writer recovery**, not proven
NFS-only HA.

A trial must track acknowledged sequence numbers separately for logs and
metrics, kill the process with small buffered writes, hard-stop/fence a node,
move the same PVC, and interrupt NFS and S3 separately. Also crash during
WAL-to-Parquet handoff and measure missing/duplicate records, replay errors,
and readiness-before-recovery. None of these runtime tests has been run.

Sources:

- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/wal/src/writer.rs#L29-L190>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/core/src/metrics/ingest.rs#L441-L454>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/core/src/logs/mod.rs#L688-L706>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/ingester/src/writer.rs#L399-L438>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/ingester/src/writer.rs#L498-L545>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/ingester/src/immutable.rs#L124-L258>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/ingester/src/wal.rs#L57-L109>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/infra/src/file_list/mod.rs#L45-L70>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/infra/src/db/sqlite.rs#L54-L84>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/promql_service/src/search/grpc/wal.rs#L156-L168>
- <https://github.com/openobserve/openobserve/issues/9481>
- <https://sqlite.org/wal.html>
- <https://kubernetes.io/docs/tasks/run-application/force-delete-stateful-set-pod/>

## Garage / S3: plausible, with relevant integration evidence

The v1.2.0 storage path uses OpenObserve's pinned fork of Rust `object_store`,
not the AWS Rust SDK. It supports an explicit endpoint, signing region,
path-style requests, normal TLS validation, multipart upload, range reads,
listing, and object deletion. These operations are available in current
Garage. The installed TrueNAS app version is still unknown.

Garage does not support atomic conditional writes (`If-Match`/`If-None-Match`).
The inspected ordinary OpenObserve telemetry path uses normal object writes,
not create-only/compare-and-swap writes. Its remote copy implementation is
explicitly unsupported; normal compaction reads and writes objects rather
than requiring server-side copying. These findings identify no immediate S3
API blocker, but are not a live compatibility guarantee.

Use a dedicated bucket/key, not the existing Nextcloud credentials. Relevant
configuration names, without secret values:

```text
ZO_S3_PROVIDER=s3
ZO_S3_SERVER_URL=https://s3.layertwo.dev
ZO_S3_REGION_NAME=garage
ZO_S3_BUCKET_NAME=<dedicated-bucket>
ZO_S3_FEATURE_FORCE_HOSTED_STYLE=false
ZO_S3_FEATURE_BULK_DELETE=false
ZO_S3_ALLOW_INVALID_CERTIFICATES=false
```

Require Garage's normal `consistent` mode. Leave optional bulk deletion and
checksum/environment overrides off unless an actual version-specific test
demonstrates their need. Garage's missing multi-range-in-one-request support
does not by itself block the inspected individual range-read path.

There is a concrete third-party deployment: Fediversity PR #1139, merged
2026-06-28, configures OpenObserve with Garage and reports an integration test
that checks objects actually arrive in the Garage bucket. This is stronger
than a generic MinIO example, but it predates v1.2.0 and uses a different,
single-node deployment. It does not certify our PostgreSQL, TLS proxy, NFS,
or failure-recovery behavior.

Important correction to the simplified docs: the v1.2.0 source permits a
single-process `ZO_LOCAL_MODE=true` deployment with both
`ZO_LOCAL_MODE_STORAGE=s3` and `ZO_META_STORE=postgres`. This can avoid NATS,
but is not a two-router/two-query cluster and does not eliminate the ingestion
WAL. Treat it as a separate topology choice, not a transparent HA workaround.

Retention must be configured in OpenObserve, not by independently expiring
live objects in Garage. The stable default is 3650 days; positive global
retentions below 3 days are rejected. Configure the intended retention
explicitly. Some deletion errors are only logged, so verify physical object
deletion as well as query results.

Before adoption, run a disposable-bucket check of small PUT/HEAD/GET, prefix
listing and pagination, range GET through the real TLS endpoint, multipart
complete/abort, and deletion. Then test v1.2.0 ingestion, cold-cache queries
after restart, compaction, retention, and recovery from a temporary S3 outage.
Startup's tiny sentinel-object check does not exercise those operations.

Sources:

- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/infra/src/storage/remote.rs#L202-L285>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/infra/src/storage/mod.rs#L342-L372>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/infra/src/storage/mod.rs#L547-L584>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/config/src/config.rs#L3731-L3744>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/config/src/config.rs#L4594-L4625>
- <https://github.com/openobserve/openobserve/blob/v1.2.0/src/config/src/config.rs#L3366-L3415>
- <https://garagehq.deuxfleurs.fr/documentation/reference-manual/s3-compatibility/>
- <https://garagehq.deuxfleurs.fr/documentation/reference-manual/known-issues/#no-conditional-writes-locking-worm-support-if-none-match>
- <https://garagehq.deuxfleurs.fr/documentation/reference-manual/configuration/#consistency_mode>
- <https://git.fediversity.eu/fediversity/fediversity/pulls/1139>

## Research checklist

- [x] Verify release and distinguish chart defaults.
- [x] Check cluster coordinator persistence and NFS guidance.
- [x] Verify OSS/Enterprise SSO and trusted-header/proxy possibilities.
- [x] Trace ingestion WAL durability and NFS recovery requirements.
- [x] Compare S3 operations and client configuration against Garage.
- [x] Integrate evidence into a recommendation and record untested behavior.
