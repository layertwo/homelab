# Forgejo SSH with Pocket ID certificates

Forgejo accepts Git-over-SSH from members of the Pocket ID group `forgejo-ssh`. Users obtain a short-lived SSH certificate from the self-hosted step-ca; the certificate principal is their Pocket ID username, not their email address.

The SSH endpoint is `code.layertwo.dev:2222`. Forgejo's SSH Service is ClusterIP-only; external Traefik publishes TCP 2222.

## Pocket ID setup

Create a public OIDC client in Pocket ID:

- Custom client ID: `step-ca-forgejo`
- Public client: enabled
- Client secret: none
- Callback URLs: `http://127.0.0.1:10000` and `http://localhost:10000`
- Allowed user groups: `forgejo-ssh`

Do not make this client confidential. step-ca uses the authorization-code flow from the user's machine, so there is no client secret to store.

## User setup

Install the `step` CLI, bootstrap trust in the CA, then request a certificate:

```bash
step ca bootstrap --ca-url https://ca.layertwo.dev --fingerprint <fingerprint>
step ssh login --provisioner pocket-id
```

Get the CA fingerprint from the CA's public root certificate:

```bash
kubectl -n step-ca get configmap step-certificates-certs \
  -o jsonpath='{.data.root_ca\.crt}' > /tmp/root_ca.crt
step certificate fingerprint /tmp/root_ca.crt
```

`step ssh login` opens Pocket ID in a browser. The resulting certificate contains only the user's Pocket ID username as a principal.

Register that exact username as an SSH principal in Forgejo under **Settings → SSH / GPG Keys**. Forgejo is configured with `SSH_AUTHORIZED_PRINCIPALS_ALLOW=username`, so email principals and arbitrary names are rejected.

Clone over SSH on the published port:

```bash
git clone ssh://git@code.layertwo.dev:2222/owner/repo.git
```

or, with a custom SSH command:

```bash
GIT_SSH_COMMAND='ssh -p 2222' git clone git@code.layertwo.dev:owner/repo.git
```

## Revocation

Removing a user from the `forgejo-ssh` Pocket ID group prevents new certificates. An already-issued certificate remains valid until its 8-hour expiry unless the matching principal is removed from the Forgejo account.

## Operations

- CA data lives in the `step-certificates` StatefulSet's `database` PVC in namespace `step-ca`.
- The CA root and SSH user CA are public; the CA keys and passwords are not. Back up the CA PVC and Helm-generated secrets.
- The step-ca root certificate is mirrored into `step-ca/step-ca-root-ca` for Traefik's backend verification. The SSH user CA public key is mirrored into `forgejo/forgejo-ssh-ca` for Forgejo.