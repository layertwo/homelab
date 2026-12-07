# SSH jump host

One stock-OpenSSH jump host at `ssh.layertwo.dev:2222` for every SSH service in the homelab. Clients
use `ssh -J` with the certificate `step ssh login` already gives them; there is no client software,
no per-service public port, and no per-service DNS record.

## Endpoint and DNS

- WAN 2222 forwards to the external Traefik VIP `172.31.0.30:2222`.
- `ssh.layertwo.dev` is **DNS-only**: publicly a CNAME to `ip.layertwo.dev`; on the LAN a CNAME to
  `proxy-external.layertwo.dev`. Cloudflare cannot proxy plain SSH.
- The host key fingerprint is `SHA256:3ad6nY5pyxyNkV6JAXXJQlFRa6iXbT4m9J7irxyaX/g`. Pin it in
  `known_hosts`.

## Authentication

- The jump trusts the step-ca SSH user CA, so any member of `ssh-users` can authenticate; removing
  someone from the group stops new certificates.
- A single `jump` account accepts the certificate principal through `AuthorizedPrincipalsCommand`.
  There are no passwords, no local accounts per user, and no keys to distribute.
- `PermitOpen` lists the destinations. The jump forwards TCP; it cannot read the SSH session,
  which is end-to-end encrypted between the client and the service.

## Client

```sshconfig
Host forgejo.layertwo.dev
  User git
  Port 2222
  ProxyJump jump@ssh.layertwo.dev:2222
```

`forgejo.layertwo.dev` is not in DNS. The jump's `/etc/ssh-jump/services` maps it to
`forgejo-ssh.forgejo.svc.cluster.local`, so the jump resolves it and opens the connection.

## Adding a service

Two entries in the `ssh-jump` namespace and one client block:

1. `ssh-jump-services` ConfigMap: `<name>:<service>` (`forgejo.layertwo.dev:forgejo-ssh.forgejo.svc.cluster.local`).
2. `PermitOpen` in the `ssh-jump-config` ConfigMap: `<name>:<port>`.
3. A `Host` block on each client, with `ProxyJump jump@ssh.layertwo.dev:2222`.

The image does not change. Restart the Deployment to pick up the ConfigMaps.

## Operations

- Image `ghcr.io/layertwo/ssh-jump`: Alpine with OpenSSH, a `jump` account and the
  principal/service scripts. Two replicas with pod anti-affinity, sharing the host key.
- The host key is in the `ssh-jump-host-key` SOPS Secret and the CA public key in the `ssh-jump-ca`
  ConfigMap. Rotate both together; clients then re-pin the host key.
- `sshd` runs as root in a locked-down pod (read-only root, minimal capabilities) because stock
  OpenSSH needs it.
- Logs are at `LogLevel VERBOSE`: the certificate principal and destination are logged for audit.
- NetworkPolicy: ingress only from `traefik-system` on 2222; egress only DNS and 2222 to the
  forwarded services.
- A jump host is a single public sshd. Keep `PermitOpen` tight; an open one is a proxy into the
  cluster.
