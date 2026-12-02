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
if len(password) < 24:
    raise SystemExit("Use a unique password of at least 24 characters")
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
