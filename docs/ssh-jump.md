# SSH jump host

One stock-OpenSSH jump host at `ssh.layertwo.dev:2222` for every SSH service in the homelab. Clients
use `ssh -J` with the certificate `step ssh login` already gives them; there is no client software,
no per-service public port, and no per-service DNS record.

## Endpoint and DNS

- WAN 2222 forwards to the external MetalLB VIP `172.31.0.31:2222`, the `ssh-jump` Service.
- `ssh.layertwo.dev` is **DNS-only**: publicly a CNAME to `ip.layertwo.dev`; on the LAN an A
  record to `172.31.0.31`. Cloudflare cannot proxy plain SSH.
- The host key fingerprint is `SHA256:3ad6nY5pyxyNkV6JAXXJQlFRa6iXbT4m9J7irxyaX/g`. Pin it in
  `known_hosts`.
- The Service is `externalTrafficPolicy: Local` so sshd sees the client IP and can penalise it. Do
  not put Traefik or another proxy in front: OpenSSH cannot read the PROXY protocol.

## Authentication

- The jump trusts the step-ca SSH user CA, so any member of `ssh-users` can authenticate; removing
  someone from the group stops new certificates.
- A single `jump` account accepts the certificate principal through `AuthorizedPrincipalsCommand`.
  There are no passwords, no local accounts per user, and no keys to distribute.
- `PermitOpen` lists the destinations. The jump forwards TCP; it cannot read the SSH session,
  which is end-to-end encrypted between the client and the service.
- The certificate must carry `permit-port-forwarding`; the step-ca template sets it. A certificate
  issued before that template change is refused for `-J` until the user runs `step ssh login` again.

## Client

```sshconfig
Host code.layertwo.dev
  User git
  Port 2222
  ProxyJump jump@ssh.layertwo.dev:2222
```

`code.layertwo.dev` is also the web host, so its DNS points at the HTTP edge. The `Host` block is
what sends SSH through the jump; without it, `ssh code.layertwo.dev` reaches the wrong place. The
jump's `/etc/ssh-jump/services` maps the name to `forgejo-ssh.forgejo.svc.cluster.local`, so the
jump resolves it and opens the connection.

## Adding a service

Two entries in the `ssh-jump` namespace and one client block:

1. `ssh-jump-services` ConfigMap: `<name>:<service>` (`code.layertwo.dev:forgejo-ssh.forgejo.svc.cluster.local`).
2. `PermitOpen` in the `ssh-jump-config` ConfigMap: `<name>:<port>`.
3. A `Host` block on each client, with `ProxyJump jump@ssh.layertwo.dev:2222`.

The image does not change. The Deployment carries `reloader.stakater.com/auto`, so ConfigMap changes restart it.

## Operations

- Image `ghcr.io/layertwo/ssh-jump`: Alpine with OpenSSH, a `jump` account and the
  principal/service scripts. Two replicas with pod anti-affinity, sharing the host key.
- The host key is in the `ssh-jump-host-key` SOPS Secret and the CA public key in the `ssh-jump-ca`
  ConfigMap. Rotate both together; clients then re-pin the host key.
- `sshd` runs as root in a locked-down pod (read-only root, minimal capabilities) because stock
  OpenSSH needs it.
- Logs are at `LogLevel VERBOSE`: the certificate principal and destination are logged for audit.
- NetworkPolicy: ingress on 2222 from any source, because the Service is exposed directly; egress
  only DNS and 2222 to the forwarded services.
- `PerSourcePenalties` bans sources that fail authentication, try an unknown user or disconnect
  unauthenticated. The pod CIDR (kubelet probes) and the LAN/VPN ranges are exempt.
- A jump host is a single public sshd. Keep `PermitOpen` tight; an open one is a proxy into the
  cluster.
