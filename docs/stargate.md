# Stargate

Stargate is a certificate-authenticated SSH jump gateway. It runs alongside the OpenSSH jump host as
a test deployment. Clients authenticate with step-ca certificates; Stargate looks up Pocket ID groups
and applies Cedar policy before forwarding.

## Endpoint

- Host: `stargate.layertwo.dev:2222` (internal DNS only)
- MetalLB VIP: `172.31.0.33`
- The public WAN 2222 forward still points at the OpenSSH jump (`172.31.0.31`); `ssh.layertwo.dev`
  is unchanged.
- Same host key as `ssh.layertwo.dev`; accept it once for the new name.

## Client

```sshconfig
Host code.layertwo.dev
  HostName code.layertwo.dev
  Port 2222
  User git
  ProxyJump jump@stargate.layertwo.dev:2222

Host kirocrew.layertwo.dev
  HostName kirocrew.layertwo.dev
  Port 2222
  User kirocrew
  ProxyJump jump@stargate.layertwo.dev:2222
```

The login is always `jump`; the certificate principal is the user. The certificate must carry
`permit-port-forwarding` and no critical options, as step-ca issues today.

## Policy

- Destinations are discovered from annotated Kubernetes Services; the services file is empty.
- The Forgejo SSH Service (`forgejo-ssh`) carries:
  `stargate.layertwo.dev/destination: code.layertwo.dev` and
  `stargate.layertwo.dev/destination-class: git`.
- The KiroCrew Service (`kirocrew`) carries:
  `stargate.layertwo.dev/destination: kirocrew.layertwo.dev` and
  `stargate.layertwo.dev/destination-class: kirocrew`.
- Stargate targets `<service>.<namespace>.svc.<cluster-domain>:2222`. The annotation accepts an
  optional `:port`; without one the port is `STARGATE_DESTINATION_PORT` (2222).
- A destination's namespace carries `stargate.layertwo.dev/enabled: "true"`. Stargate discovers
  only Services in labeled namespaces, and its egress reaches only them; an absent or `"false"`
  label means the destination is unknown and unreachable. A new destination needs the annotation,
  the namespace label, and a Cedar rule.
- Each destination's own NetworkPolicy decides who may reach it; Forgejo and KiroCrew admit only
  `ssh-jump` on 2222.
- The Cedar policy permits `Group::"ssh-users"` to `DestinationClass::"git"` and
  `DestinationClass::"kirocrew"`.
- Unknown users, directory errors, unknown destinations, and Cedar errors deny.

## Pocket ID client

Create one confidential OAuth client named `stargate`:

- Enable client credentials.
- Grant "As itself" access to the Pocket ID API with `users:read`.
- Put the client ID and secret in
  `clusters/home/apps/network/ssh-jump/stargate/secrets-stargate.sops.yml` and reconcile:

```bash
sops clusters/home/apps/network/ssh-jump/stargate/secrets-stargate.sops.yml
```

Stargate requests `resource=https://idp.layertwo.dev/api` and `scope=users:read`, then queries
`/api/admin/users?search={principal}` and reads `userGroups[].name`.

## Deployment

Files live in `clusters/home/apps/network/ssh-jump/stargate/`.

- `release.yml` is an app-template HelmRelease for the Deployment, Service, PDB, NetworkPolicy,
  and RBAC for Service discovery.
- `configmap.yml` holds the static services file and Cedar policy. The SOPS Secret and DNSEndpoint
  stay separate.
- Two replicas, non-root UID/GID 65532, read-only root, no capabilities, RuntimeDefault seccomp.
- Reuses the `ssh-jump-host-key` Secret and `ssh-jump-ca` ConfigMap.
- No PROXY protocol; the Service sends client connections directly.
- Health: `GET :8080/healthz`.
- Graceful shutdown: `terminationGracePeriodSeconds: 40`.

## Operations

```bash
kubectl -n ssh-jump get pods -l app.kubernetes.io/name=stargate
kubectl -n ssh-jump logs -l app.kubernetes.io/name=stargate
kubectl -n ssh-jump get svc stargate
```

Logs are JSON and include one audit line per decision.

To add a destination, label its namespace `stargate.layertwo.dev/enabled: "true"` and annotate a
ClusterIP Service; the watcher picks it up without a restart.

## Testing

```bash
ssh -v -J jump@stargate.layertwo.dev:2222 code.layertwo.dev
```

A denied destination should fail the channel:

```bash
ssh -p 2222 -J jump@stargate.layertwo.dev:2222 example.com
```

## Cutover

Not part of this test deployment:

- Change the WAN 2222 forward from `172.31.0.31` to `172.31.0.33` (router config outside this repo).
- Repoint the internal `ssh.layertwo.dev` record to `172.31.0.33`. Keep the public
  `ssh.layertwo.dev` CNAME; it points at the WAN, not the VIP.
- Add a public `stargate.layertwo.dev` record if needed.

The old jump stays available until then. The host key and CA are shared: keep
`secrets-host-key.sops.yml`, `ssh-ca.yml`, and the `ssh-jump` namespace when removing the old jump.
