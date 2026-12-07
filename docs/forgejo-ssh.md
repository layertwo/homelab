# Forgejo SSH with Pocket ID certificates

Forgejo accepts Git-over-SSH from members of the Pocket ID group `ssh-users`. Users obtain a
short-lived SSH certificate from the shared [step-ca](step-ca.md); the certificate principal is
their Pocket ID username, not their email address. Forgejo is reached through the shared
[SSH jump host](ssh-jump.md), so Forgejo itself has no public port.

## Prerequisites

- step-ca is deployed and reachable at `https://ca.layertwo.dev`.
- The user is in the Pocket ID group `ssh-users`.
- The user's Forgejo username exactly matches their Pocket ID username.
- The user has the `Host` block below in `~/.ssh/config`.

## User setup

Bootstrap trust in the CA and get a certificate:

```bash
step ca bootstrap --ca-url https://ca.layertwo.dev --fingerprint <fingerprint>
step ssh login --provisioner pocket-id
```

See [step-ca](step-ca.md) for the fingerprint and Pocket ID client setup.

Add the jump and the advertised name to `~/.ssh/config`:

```sshconfig
Host code.layertwo.dev
  User git
  Port 2222
  ProxyJump jump@ssh.layertwo.dev:2222
```

`code.layertwo.dev` is also the web host; its DNS points at the HTTP edge, so the `Host` block is
what routes SSH through the jump to Forgejo's in-cluster Service. Then clone:

```bash
git clone ssh://git@code.layertwo.dev/owner/repo.git
```

`known_hosts` ends up with two keys: the jump host's for `ssh.layertwo.dev` and Forgejo's for
`[code.layertwo.dev]:2222`. Both hops authenticate the same certificate; the jump allows only the
Forgejo destination, and Forgejo authorizes the certificate principal.

Register that username as an SSH principal in Forgejo under **Settings → SSH / GPG Keys**. Forgejo
is configured with `SSH_AUTHORIZED_PRINCIPALS_ALLOW=username`, so email principals and arbitrary
names are rejected. Pocket ID usernames are admin-controlled; do not allow users to rename
themselves to another person's Forgejo username.

## Revocation

Removing a user from the `ssh-users` Pocket ID group prevents new certificates and new jump
connections. An already-issued certificate remains valid until its 8-hour expiry unless the
matching principal is removed from the Forgejo account.

## Operations

- Forgejo trusts the CA public key from the `forgejo-ssh-ca` ConfigMap; update it if the CA is
  rotated.
- `SSH_DOMAIN=code.layertwo.dev`, `SSH_PORT=22` (the advertised clone URL) and
  `SSH_LISTEN_PORT=2222` (the built-in server). The name is also the web host; the client block routes SSH through the jump.
- The `forgejo-ssh` Service is ClusterIP; only the `ssh-jump` namespace may reach 2222. The jump
  resolves `forgejo-ssh.forgejo.svc` and maps it to `code.layertwo.dev`; see
  [ssh-jump](ssh-jump.md).
- The CA's private material and backup scope are documented in [step-ca](step-ca.md).
