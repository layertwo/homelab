# Marimohub

Marimohub runs a single personal marimo workspace at `https://marimo.layertwo.dev`. Flux deploys it from `clusters/home/apps/cloud/marimohub`; kernel Pods run separately in `marimo-kernels`.

## Access

Authentication uses Pocket ID. The exact login boundary is membership in the Pocket ID group `marimohub`, selected under the OIDC client's Access tab. The required `MARIMOHUB_AUTH_ALLOWED_EMAIL_DOMAINS=pm.me` value only filters a public email provider; it is not a user allowlist. Do not switch the client to All users.

The owner's email is stored only as `MARIMOHUB_SUPER_ADMINS` in the SOPS Secret. `MARIMOHUB_DEFAULT_ROLE=none` and `MARIMOHUB_PROJECT_CREATION=restricted` prevent ordinary authenticated users from receiving automatic access or creating projects.

## Operator values

Before deployment, fill these values:

- Six SOPS Secret keys in `secrets-marimohub`: R2 access key ID/secret, Pocket ID client ID/secret, a random session secret from `openssl rand -hex 32`, and the owner's Pocket ID email in `MARIMOHUB_SUPER_ADMINS`.
- `release.yml`: R2 bucket and account ID only; both Pocket ID client credentials stay encrypted.

Create a private R2 Standard bucket dedicated to marimohub and an API token limited to that bucket. Marimohub requires atomic conditional writes and rejects stores that fail its startup preflight.

The custom hub image `ghcr.io/layertwo/marimohub:0.7.8` adds `@kubernetes/client-node` to the pinned upstream image. CI must publish it before the HelmRelease can become ready. Pin the published digest after the first build.

## Persistence and limits

The R2 bucket is the source of truth for notebooks, workspace captures, history, and session state. A separate backup of that bucket is recommended but not currently configured.

Two API replicas keep the hub control plane available. Kernel Pods are not replicated: node failure ends the active session, and unsaved edits newer than the last successful capture can be lost. Proxy kernel exposure serves notebook code on the hub origin, so only trusted notebook authors should have access.
