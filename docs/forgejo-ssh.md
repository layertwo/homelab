# Forgejo SSH with Pocket ID certificates

Forgejo accepts Git-over-SSH from members of the Pocket ID group `forgejo-ssh`. Users obtain a short-lived SSH certificate from the self-hosted step-ca; the certificate principal is their Pocket ID username, not their email address.

The SSH endpoint is `code.layertwo.dev:2222`. Forgejo's SSH Service is ClusterIP-only; external Traefik publishes TCP 2222.

## Pocket ID setup

Create a public OIDC client in Pocket ID:

- Custom client ID: `step-ca-forgejo`
- Public client: enabled
- Client secret: none
- Callback URLs: `http://127.0.0.1:10000` and `http://localhost:10000`
- Allowed user groups: `forgejo-ssh` (the group **name**, not the friendly name)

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

The Forgejo username and the Pocket ID username must match exactly. Register that username as an SSH principal in Forgejo under **Settings → SSH / GPG Keys**. Forgejo is configured with `SSH_AUTHORIZED_PRINCIPALS_ALLOW=username`, so email principals and arbitrary names are rejected. Pocket ID usernames are admin-controlled; do not allow users to rename themselves to another person's Forgejo username.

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

- The CA identity lives in the `step-certificates-config`, `step-certificates-certs`, and `step-certificates-secrets` ConfigMaps plus the two Helm-generated password Secrets in namespace `step-ca`. The chart stores the CA private keys in ConfigMaps, so restrict read access to namespace administrators; anyone who can read them can issue certificates. The PVC holds only the badger certificate/revocation database.
- Back up all five objects and the PVC. Restoring only the PVC and letting the install-time bootstrap Job run would re-run `step ca init`, generate a new CA, and invalidate every issued certificate and both mirrored public keys.
- The bootstrap Job runs only on install. Changing the Pocket ID group, template, lifetimes, or CA URL requires a release reinstall, which also regenerates the CA. Treat those values as part of the initial install.
- The OIDC provisioner also permits x509 issuance. Nothing in this cluster trusts those certificates, but the capability is broader than SSH-only.
- The step-ca root certificate is mirrored into `step-ca/step-ca-root-ca` for Traefik's backend verification. The SSH user CA public key is mirrored into `forgejo/forgejo-ssh-ca` for Forgejo.