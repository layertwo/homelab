# Observability operations

The new observability HelmReleases are initially **suspended**. Their presence
in Git is not evidence of a live deployment. Enable them only through the
staged storage, credential, and restore checks below.

| Component | Instances | Data |
|---|---:|---|
| Grafana | 2 | Shared `cnpg-grafana` settings database |
| VictoriaMetrics | 1 | 20Gi NFS, 90-day metrics retention |
| VictoriaLogs | 1 | 50Gi NFS, 30-day log retention |
| Alloy / node exporter | One per node | Local read positions / no historical store |
| kube-state-metrics | 1 | No persistent data |

Only Grafana is active-active. A backend outage pauses its collection and
queries; there is no second historical database. The two telemetry PVCs are
RWX to permit **read-only snapshot backup Jobs**, not multiple database writers.

## Staged enablement

1. Build/review these manifests locally using the validation command below.
   Provision the three Secrets described in this guide as SOPS-encrypted files
   and include each in its app's Kustomization. No credentials were generated
   or inserted during implementation.
2. Confirm free space and quotas on TrueNAS, NFS v4.1 hard-mount behavior, and
   that all four K3S node IPs may mount the shares. Use the existing
   [NFS troubleshooting guide](storage.md#nfs-access-denied-by-server-on-a-newly-added-node).
   Do not silently substitute another storage class.
3. In a planned validation deployment, change only the two backend
   HelmReleases to `spec.suspend: false` through Git and reconcile Flux. Use
   synthetic data first. Inspect PVC binding, storage errors, memory pressure,
   configured retention and flush behavior. Measure representative ingestion
   and query load before normal collection.
4. Verify known-flushed synthetic data through a controlled restart of each
   single writer. NFS interruption/power-off tests require a separately approved
   maintenance window and fencing; they were not performed by local tests.
   Stop if data outside the documented buffering window disappears, the database
   needs repair, or NFS performance is unacceptable.
5. Enable node exporter, kube-state-metrics, and Alloy, then verify every node
   and source appears once. Finally enable Grafana after its owner-only OIDC
   client/Secret and PostgreSQL database are ready.
6. Verify both Grafana replicas are on different nodes, login and token refresh
   work, a valid unassigned Pocket ID account is denied, and shutting down one
   frontend leaves the other usable. Do not assume a PDB prevents node outages.
7. Run a manual backup and isolated restore before unsuspending the schedules.
   Check old completed-set cleanup and failed-job visibility.

The CNPG manifest provisions a small database independently of Grafana's
HelmRelease suspension. The ClusterIP services, ingress definitions, and
source-restricted syslog Service are also ordinary GitOps resources. Suspension
does not mean every supporting object is absent.

## Collection and external producers

Native metrics scraping uses verified API-server TLS and its node-proxy API
for kubelet/cAdvisor metrics. This requires `nodes/proxy` access for the metrics
service account. It intentionally does not assume kubeadm scheduler/controller
endpoints exist in K3S. Add external application targets to the explicit
scrape configuration; do not duplicate an existing job's targets.

Alloy reads node-local pod files, both normal journal locations, and Kubernetes
events. Its RBAC does not grant access to Kubernetes Secrets. Local read
positions live in `/var/lib/alloy-observability` on each node; these are not a
local-path PVC or a second archive. Node disk loss/log rotation can still lose
unsent records. Event collection has a single cluster owner, but ownership
changes can replay events up to the Kubernetes event TTL; it is not exactly-once.

For syslog, get the internal address with `kubectl -n monitoring get svc syslog`:

- RFC3164: TCP or UDP **5514**. These messages lack a timezone/year, so they use
  receipt time rather than guessing a timestamp. Prefer TCP for delivery.
- RFC5424: TCP **6601**, preserving the incoming timestamp and full message.
- Only `172.31.0.8/32` is allowed initially. Update the explicit source-IP list
  for other devices, preserving `externalTrafficPolicy: Local`; verify that
  rejected source IPs cannot submit records. NodePort allocation is disabled
  so node addresses cannot bypass the LoadBalancer source restriction; check
  this in live validation too. Syslog is not Internet-facing.

An external agent can use the authenticated Loki push endpoint. For a manual
test, this prompts for the ingestion password rather than putting it in shell
history:

```sh
curl --fail --user ingest \
  --header 'Content-Type: application/stream+json' \
  --data-binary '{"_msg":"external-ingestion-test","service":"manual"}' \
  https://logs-ingest.layertwo.dev/insert/jsonline
```

An OTLP/HTTP exporter uses
`https://logs-ingest.layertwo.dev/insert/opentelemetry` as its base endpoint;
clients which require a complete logs URL use `/insert/opentelemetry/v1/logs`.
Configure its BasicAuth header from a protected credential file or secret,
not a committed config. Raw text files need an agent/parser; “any source” does
not mean proprietary formats are decoded automatically.

For custom Prometheus-format metrics:

```sh
printf 'manual_probe{source="manual"} 1\n' | curl --fail --user ingest \
  --data-binary @- https://metrics-ingest.layertwo.dev/api/v1/import/prometheus
```

Metrics may not appear immediately because VictoriaMetrics has a query latency
offset. Distinguish expected query delay from ingestion or durability failure.

## Ingestion credentials

External log and metric producers use a dedicated machine credential, not
your Pocket ID password. Traefik requires the `observability-ingestion` Secret
in `monitoring`, with a `users` key containing a bcrypt htpasswd record.
Without the Secret, ingestion routes fail closed.

Install `sops`, Python 3, and `htpasswd` (`apache2-utils` on Debian). From the
repository root, this prompts through your terminal and sends only encrypted
YAML to disk; neither the plaintext password nor htpasswd hash is a command
line argument:

```sh
set -o pipefail
python3 - <<'PY' | sops --encrypt --input-type json --output-type yaml \
  --filename-override clusters/home/apps/monitoring/observability-ingress/secrets-ingestion.sops.yml \
  /dev/stdin > clusters/home/apps/monitoring/observability-ingress/secrets-ingestion.sops.yml
import getpass
import json
import subprocess

password = getpass.getpass("New ingestion password (save in your password manager): ")
if len(password) < 24 or len(password.encode()) > 72:
    raise SystemExit("Use 24+ characters and no more than 72 UTF-8 bytes")
record = subprocess.run(
    ["htpasswd", "-niB", "ingest"], input=password + "\n",
    text=True, capture_output=True, check=True,
).stdout.strip()
print(json.dumps({
    "apiVersion": "v1", "kind": "Secret", "type": "Opaque",
    "metadata": {"name": "observability-ingestion", "namespace": "monitoring"},
    "stringData": {"users": record},
}))
PY
```

Check the command succeeded and the file is SOPS-encrypted before staging it.
Add `secrets-ingestion.sops.yml` to that directory's `kustomization.yml` after
creating it. Do not commit a failed/empty output file or plaintext credentials.
Restrict the Garage backup key and the Grafana OIDC client separately.

The internal HTTPS endpoints accept **POST only**:

| Host | Paths |
|---|---|
| `logs-ingest.layertwo.dev` | `/insert/jsonline`, `/insert/loki/api/v1/push`, `/insert/opentelemetry/v1/logs` |
| `metrics-ingest.layertwo.dev` | `/api/v1/write`, `/api/v1/import/prometheus` |

Query, snapshot, delete, and administrative endpoints are intentionally not
routed. BasicAuth is removed before requests reach the storage service.
Inside the cluster, trusted collectors use the ClusterIP services directly.
These are not isolated from other pods by a NetworkPolicy; do not treat an
untrusted workload as a separate telemetry tenant.

## Grafana and Pocket ID

Create a dedicated confidential OIDC client in Pocket ID with redirect URI
`https://grafana.layertwo.dev/login/generic_oauth`. Assign only your owner
account to it. Copy your account's subject/user UUID from Pocket ID, not your
email address or display name. The Grafana role expression independently
requires that exact subject and denies every other identity.

The configured authorization/token/userinfo/JWKS paths were checked against
the public discovery document at
`https://idp.layertwo.dev/.well-known/openid-configuration`. A full login,
refresh, rejection of an unassigned user, and logout still need live testing.

Create the required SOPS Secret without a plaintext staging file:

```sh
set -o pipefail
python3 - <<'PY' | sops --encrypt --input-type json --output-type yaml \
  --filename-override clusters/home/apps/monitoring/grafana/secrets-grafana.sops.yml \
  /dev/stdin > clusters/home/apps/monitoring/grafana/secrets-grafana.sops.yml
import getpass
import json
import secrets
import uuid

client_id = getpass.getpass("Pocket ID client ID: ").strip()
client_secret = getpass.getpass("Pocket ID client secret: ")
owner = str(uuid.UUID(getpass.getpass("Owner subject UUID: ").strip()))
admin_password = getpass.getpass("Break-glass admin password (save in password manager): ")
if not client_id or not client_secret or len(admin_password) < 24 or len(admin_password.encode()) > 72:
    raise SystemExit("Client credentials required; admin password must have 24+ characters, at most 72 bytes")
print(json.dumps({
    "apiVersion": "v1", "kind": "Secret", "type": "Opaque",
    "metadata": {"name": "observability-grafana", "namespace": "monitoring"},
    "stringData": {
        "client-id": client_id, "client-secret": client_secret, "owner-sub": owner,
        "admin-user": "admin", "admin-password": admin_password,
        "secret-key": secrets.token_urlsafe(48),
    },
}))
PY
```

Check encryption and add `secrets-grafana.sops.yml` to Grafana's Kustomization.
Both frontend pods use the same Secret and PostgreSQL database. Preserve the
`secret-key` across upgrades/restores: rotating it is not ordinary credential
rotation and can make stored Grafana credentials unreadable.

Grafana is suspended until these real credentials exist. Its owner-validation
init container rejects malformed subject IDs before evaluating the OIDC rule.
The local `admin` login is a break-glass path, not a shared SSO identity; protect
that password. Other Pocket ID users are not automatically given Viewer access.

The `Homelab cluster` dashboard uses direct node exporter, cAdvisor, and
kube-state-metrics queries, with no hidden recording-rule dependency. The
`Homelab logs` dashboard shows recent logs; use Explore with the VictoriaLogs
data source for LogsQL filtering and live tail.

## Garage backup credentials

Create one dedicated backup bucket (for example `homelab-observability-backups`)
and one Garage key with read/write access to that bucket. Do not reuse the
Nextcloud bucket/key or grant Garage administration/ownership. See the
[Garage runbook](../clusters/home/apps/cloud/garage/README.md) for the commands
to run on the TrueNAS app. The key needs listing, reading, writing, and deleting
backup objects for retention.

The Secret `observability-garage` has these keys:

| Key | Value |
|---|---|
| `GARAGE_BUCKET` | Dedicated bucket name, without `s3://` or a prefix |
| `S3_ENDPOINT` | `https://s3.layertwo.dev` |
| `AWS_REGION` | `garage` |
| `AWS_ACCESS_KEY_ID` | Dedicated Garage key ID |
| `AWS_SECRET_ACCESS_KEY` | Dedicated Garage secret |

Use the same stdin-to-SOPS technique as above; do not write plaintext to a file:

```sh
set -o pipefail
python3 - <<'PY' | sops --encrypt --input-type json --output-type yaml \
  --filename-override clusters/home/apps/monitoring/observability-backups/secrets-garage.sops.yml \
  /dev/stdin > clusters/home/apps/monitoring/observability-backups/secrets-garage.sops.yml
import getpass
import json

bucket = getpass.getpass("Dedicated Garage bucket name: ").strip()
key = getpass.getpass("Garage access key ID: ").strip()
secret = getpass.getpass("Garage secret key: ")
if not bucket or not key or not secret:
    raise SystemExit("All values are required")
print(json.dumps({
    "apiVersion": "v1", "kind": "Secret", "type": "Opaque",
    "metadata": {"name": "observability-garage", "namespace": "monitoring"},
    "stringData": {"GARAGE_BUCKET": bucket, "S3_ENDPOINT": "https://s3.layertwo.dev",
                   "AWS_REGION": "garage", "AWS_ACCESS_KEY_ID": key,
                   "AWS_SECRET_ACCESS_KEY": secret},
}))
PY
```

Verify encryption, then add the file to the backup Kustomization. The R2 secret
already used by Gatus backs up Grafana's PostgreSQL separately; it is not copied
or reused as a Garage credential.

## Backups and restore acceptance

The suspended `metrics-backup` and `logs-backup` CronJobs run at **03:15 and
03:45 UTC**, respectively, once enabled. Only enable the schedules after one
successful isolated restore. Each job has no Kubernetes API token, mounts its
database PVC read-only, and uses a single application-consistent snapshot set.

- Metrics: native `vmbackup` creates the snapshot, uploads it, and cleans it up.
- Logs: the Python helper records all partition snapshot paths; rclone uploads
  them; cleanup deletes only those snapshots after a successful upload.
- `_SUCCESS` is written after data and manifest uploads. Only marked sets count
  toward the **seven-completed-backup** retention policy.
- Failed/incomplete uploads do not prune the last good backups. They are not
  automatically deleted: inspect them before manual cleanup.
- A retention failure fails the job even if the current backup already has its
  success marker. A log snapshot cleanup failure also fails the job; the uploaded
  backup remains available. Inspect failed-job logs and retained snapshots.
- An empty VictoriaLogs snapshot list is rejected, not committed as a successful
  empty backup that could replace a previous useful backup.

Objects are under `<bucket>/metrics/metrics-backup-<job timestamp>/` and
`<bucket>/logs/logs-backup-<job timestamp>/`. Never reuse a completed run ID for
a manual backup. To request a manual job after prerequisites are met, use the
current UTC epoch minute, matching CronJob naming:

```sh
kubectl -n monitoring create job --from=cronjob/metrics-backup \
  "metrics-backup-$(($(date +%s) / 60))"
kubectl -n monitoring create job --from=cronjob/logs-backup \
  "logs-backup-$(($(date +%s) / 60))"
```

Wait for completion, not merely pod creation, and check both the manifest and
success marker in Garage. Avoid starting a manual job while its scheduled job
is running; CronJob concurrency policy does not govern manually created Jobs.

### Restore into isolated storage first

1. Select a marked backup set and create an empty temporary NFS PVC. Never
   restore over a running database or delete its current data to test backups.
2. Metrics: run matching `victoriametrics/vmrestore:v1.157.0` with
   `-src=s3://<bucket>/metrics/<run-id>`, `-storageDataPath=/restore`,
   `-customS3Endpoint=https://s3.layertwo.dev`, and `-s3ForcePathStyle=true`.
   Provide the same AWS environment keys through a Secret, not CLI arguments.
3. Logs: use rclone to copy `<bucket>/logs/<run-id>/partitions/` into
   `/restore/partitions/` on the temporary PVC. Verify the downloaded partitions
   match `manifest.json`. Do not copy snapshot source paths into a live tree.
4. Start a separate matching-version VictoriaMetrics/VictoriaLogs instance
   with `/restore` as its data path, isolated service names, and no ingestion.
   Query known, sequence-tagged records and the expected time range. Keep the
   restored retention window large enough to include those sample timestamps.
5. Record results and only then enable normal backup schedules. Dispose of the
   temporary restore resources deliberately; do not automate deletion of a
   PVC whose ownership is unclear.

Garage and the live NFS shares both depend on TrueNAS. These backups recover
logical mistakes/corruption; they are **not off-site disaster recovery**.

## Recovery and failure boundaries

For an ordinary backend pod restart, retain its PVC and allow the same
StatefulSet ordinal to recover. For a confirmed dead node, allow recovery on a
healthy node with that same PVC. If a node is merely `NotReady` or partitioned,
**do not force-delete its stateful pod until the old writer is stopped/fenced**.
RWX, RWO, and a replica count of one are not fencing mechanisms.

Inspect backend logs, database readiness, mount errors, disk fullness/read-only
status, and exporter scrape health. Monitor `up`, backend process metrics,
ingestion errors, and Kubernetes failed Jobs. Normal Grafana dashboards and
alerting are available; this deployment does not install custom notifications
or claim an alert was delivered.

Known-flushed test records must remain readable without repair after approved
recovery tests. Record the configured database flush intervals and observed
loss of recently buffered samples. A successful acknowledgment is not treated
as proof that every byte already reached stable NAS storage. VictoriaLogs's NFS
crash behavior remains a best-effort, validation-gated homelab choice.

## Local validation

Install Python 3 with `PyYAML==6.0.3`, Helm, and kubectl, then run:

```sh
python3 tests/observability/check.py
```

This renders exact chart versions, builds the new Kustomizations, and runs the
manifest, credential-validation, and backup safety tests. Optional native
binary checks run when `ALLOY_BINARY`, `VICTORIA_METRICS_BINARY`,
`VICTORIA_LOGS_BINARY`, `VMBACKUP_BINARY`, and `VMRESTORE_BINARY` are set to the
pinned versions used by the manifests. The CI workflow supplies these binaries.

Those native tests exercise snapshots/restores on a temporary local filesystem.
They do **not** test your NFS server, S3 permissions, CSI behavior, Grafana login,
or a Kubernetes node failure. These remain explicit live acceptance gates.
