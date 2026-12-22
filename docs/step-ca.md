# step-ca

A self-hosted Smallstep certificate authority in the `step-ca` namespace. It issues short-lived SSH user certificates through Pocket ID and exposes its public SSH CA key for any SSH service in the homelab.

## Endpoint

`https://ca.layertwo.dev`

Published through the external Traefik instance, by both public and internal DNS. The Cloudflare record is DNS-only (`cloudflare-proxied: "false"`): a proxied record would terminate TLS at Cloudflare's edge and serve a publicly trusted certificate instead of step-ca's.

Traefik passes TLS through to step-ca, which serves a certificate from its own intermediate. There is no publicly trusted certificate on this endpoint: `step` verifies it against the CA root pinned in `defaults.json`, and browsers/plain `curl` will reject it unless they trust that root.

## Pocket ID

Create one public OIDC client for step-ca:

- Custom client ID: `step-ca`
- Public client: enabled
- Client secret: none
- Callback URLs: `http://127.0.0.1:10000` and `http://localhost:10000`
- Allowed user group name: `ssh-users`

The client has no secret. step-ca uses the authorization-code flow with PKCE from the user's machine.

## User login

```bash
step ca bootstrap --ca-url https://ca.layertwo.dev --fingerprint <fingerprint>
step ssh login --provisioner pocket-id
```

Get the fingerprint:

```bash
kubectl -n step-ca get configmap step-certificates-certs \
  -o jsonpath='{.data.root_ca\.crt}' > /tmp/root_ca.crt
step certificate fingerprint /tmp/root_ca.crt
```

Certificates last 8 hours. Their only principal is the Pocket ID `preferred_username`; the email claim is never used. The SSH transport uses the hybrid `mlkem768x25519-sha256` key exchange; certificate signatures remain ECDSA, since OpenSSH and Forgejo do not yet support a post-quantum signature algorithm.

## Consuming the SSH CA

The public SSH user CA key is published as:

```bash
kubectl -n step-ca get configmap step-ca-ssh-user-ca \
  -o jsonpath='{.data.ssh_user_ca_key\.pub}'
```

Any SSH service that trusts this key accepts certificates issued by step-ca. A consumer must also accept the certificate principal as a valid account name.

Certificates also carry `permit-port-forwarding`, which the gateway needs for `ssh -J`. The OIDC
provisioner's SSH template owns that extension; a template change only affects certificates issued
afterwards, so re-run `step ssh login`.

Removing a user from `ssh-users` prevents new certificates. Existing certificates remain valid until expiry.

## Operations

- The CA is generated once with `step ca init --helm`; the HelmRelease uses the chart's `inject` path, not the deprecated bootstrap Job.
- CA private keys and the CA password live in the SOPS-encrypted `secrets-step-ca` Secret. Public certificates and the OIDC provisioner config live in `release.yml` and the `public-ca` ConfigMap.
- step-ca uses a CNPG PostgreSQL cluster (`cnpg-step-ca`, two instances on `sunbeam-nfs-csi`), not Badger. The DSN is in the same SOPS Secret; the password is CNPG's generated `cnpg-step-ca-app` Secret, injected as `PGPASSWORD`.
- Two step-ca replicas share that database, with required pod anti-affinity across nodes. The chart's "only one replica" note assumes its default per-pod Badger backend; with an external database and injected config, replicas are interchangeable.
- CNPG backs the database up to R2 through the `cloudnativepg-r2` ObjectStore.
- Changing the group, template, lifetimes, or CA URL is a normal GitOps edit to `release.yml`; it does not regenerate the CA.
- The OIDC provisioner also permits x509 issuance. Nothing in this cluster trusts those certificates, but the capability is broader than SSH-only.