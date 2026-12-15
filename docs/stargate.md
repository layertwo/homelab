# Stargate

Stargate is the SSH jump gateway for every SSH service in the homelab, at `stargate.layertwo.dev:2222`.
Clients authenticate with a step-ca certificate; Stargate looks up the user's Pocket ID groups and
applies Cedar policy before forwarding. There is no per-service public port and no per-service DNS
record.

## Endpoint and DNS

- WAN 2222 forwards to the external MetalLB VIP `172.31.0.33`, the `stargate` Service. The router
  forward is configured outside this repo.
- `stargate.layertwo.dev` is **DNS-only**: publicly a CNAME to `ip.layertwo.dev`; on the LAN an A
  record to `172.31.0.33`. Cloudflare cannot proxy plain SSH.
- `ssh.layertwo.dev` still resolves to the same WAN IP and internal VIP, so it reaches Stargate too.
- The host key is unchanged: `SHA256:3ad6nY5pyxyNkV6JAXXJQlFRa6iXbT4m9J7irxyaX/g`.
- The Service is `externalTrafficPolicy: Local` so Stargate sees the client IP.
- No PROXY protocol: the Service sends client connections directly.

## Client

```sshconfig
Host code.layertwo.dev
  User git
  Port 2222
  ProxyJump jump@stargate.layertwo.dev:2222

Host kirocrew.layertwo.dev
  User kirocrew
  Port 2222
  ProxyJump jump@stargate.layertwo.dev:2222
```

The login is always `jump`; the certificate principal is the user. The certificate must carry
`permit-port-forwarding` and no critical options, as step-ca issues today. A certificate issued
before the step-ca template added `permit-port-forwarding` is refused until the user runs
`step ssh login` again.

`code.layertwo.dev` is also the web host, so its DNS points at the HTTP edge. The `Host` block is
what sends SSH through the gateway; without it, `ssh code.layertwo.dev` reaches the wrong place.

## Policy

- Destinations are discovered from annotated Kubernetes Services; the services configmap is empty.
- The Forgejo SSH Service (`forgejo-ssh`) carries:
  `stargate.layertwo.dev/destination: code.layertwo.dev` and
  `stargate.layertwo.dev/destination-class: git`.
- The KiroCrew Service (`kirocrew`) carries:
  `stargate.layertwo.dev/destination: kirocrew.layertwo.dev` and
  `stargate.layertwo.dev/destination-class: kirocrew`.
- Stargate targets `<service>.<namespace>.svc.<cluster-domain>:2222`. The annotation accepts an
  optional `:port`; without one the port is `STARGATE_DESTINATION_PORT` (2222).
- A destination's namespace carries `stargate.layertwo.dev/enabled: "true"`. Stargate discovers
  only Services in labeled namespaces; an absent or `"false"` label means the destination is
  unknown. A new destination needs the annotation, the namespace label, and a Cedar rule.
- Stargate's NetworkPolicy restricts ingress on 2222 and 8080, and egress on 2222 to namespaces
  labeled `stargate.layertwo.dev/enabled: "true"` plus DNS, Traefik on 443, and the Kubernetes API.
  Each destination's own NetworkPolicy is the second gate; Forgejo and KiroCrew admit only
  `ssh-jump` on 2222.
- The Cedar policy permits `Group::"ssh-users"` to `DestinationClass::"git"` and
  `DestinationClass::"kirocrew"`.
- Unknown users, directory errors, unknown destinations, and Cedar errors deny.

## Pocket ID client

Stargate authenticates to Pocket ID with a confidential OAuth client named `stargate`:

- Enable client credentials.
- Grant "As itself" access to the Pocket ID API with `users:read`.
- Put the client ID and secret in
  `clusters/home/apps/network/stargate/secrets-stargate.sops.yml`; the release reads both
  with `directory.oidc.clientIDSecret` and `clientSecret`. Reconcile with:

```bash
sops clusters/home/apps/network/stargate/secrets-stargate.sops.yml
```

Stargate requests `resource=https://idp.layertwo.dev/api` and `scope=users:read`, then queries
`/api/admin/users?search={principal}` and reads `userGroups[].name`. Every connection does this
lookup, so Pocket ID is in the path of every SSH and git connection: if the directory is down or
slow, Stargate denies.

## Deployment

Files live in `clusters/home/apps/network/stargate/`.

- `release.yml` is a HelmRelease for the Stargate chart; the source is
  `clusters/home/apps/charts/oci/stargate.yml`, pulled from
  `oci://code.layertwo.dev/lucas/charts/stargate`.
- `configmap.yml` holds the static services file and Cedar policy; the chart mounts it. The SOPS
  Secret and DNSEndpoint stay separate.
- The chart's NetworkPolicy restricts ingress only; `networkpolicy.yml` pins egress to labeled
  destination namespaces on 2222, DNS, Traefik on 443, and the Kubernetes API.
- Two replicas, non-root UID/GID 65532, read-only root, no capabilities, RuntimeDefault seccomp.
- Reuses the `ssh-jump-host-key` Secret and `ssh-jump-ca` ConfigMap in the same directory.
  Rotate both together; clients then re-pin the host key.
- Health: `GET :8080/healthz`.
- Graceful shutdown: `terminationGracePeriodSeconds: 40`.
- The image is `code.layertwo.dev/lucas/stargate`, served by Forgejo's registry.

## Operations

```bash
kubectl -n ssh-jump get pods -l app.kubernetes.io/name=stargate
kubectl -n ssh-jump logs -l app.kubernetes.io/name=stargate
kubectl -n ssh-jump get svc stargate
```

Logs are JSON and include one audit line per decision. To add a destination, label its namespace
`stargate.layertwo.dev/enabled: "true"` and annotate a ClusterIP Service; the watcher picks it up
without a restart.

## Testing

```bash
ssh -v -p 2222 git@code.layertwo.dev            # allowed, git
ssh -p 2222 kirocrew@kirocrew.layertwo.dev 'echo ok'
ssh -p 2222 -J jump@stargate.layertwo.dev:2222 root@172.31.0.10   # must be denied
```
