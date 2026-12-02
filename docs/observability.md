# Observability operations

The new observability HelmReleases are initially **suspended**. Their presence
in Git is not evidence of a live deployment. Enable them only through the
staged storage, credential, and restore checks below.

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
