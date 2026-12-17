# Reticulum

A [Reticulum](https://reticulum.network/) presence: a **transport node** (`rnsd`) and an **LXMF
propagation node** (`lxmd`), reachable at `1.rns.layertwo.dev:4242`. Reticulum is not HTTP, so it
does not go through Traefik; the transport node is served directly by a MetalLB LoadBalancer on
the `external` pool. Design and rationale: [design doc](plans/2026-09-09-reticulum-design.md).

## How it works

| Piece | Where |
|---|---|
| Transport node | `rnsd`, namespace `reticulum`, listening on TCP 4242 with an IFAC-protected Backbone interface |
| Public entry point | MetalLB LoadBalancer `reticulum-lb` (`external` pool); the WAN forward on TCP 4242 is declared by the `unifi-port-forward.fiskhe.st/mapping` annotation |
| LAN entry point | The same LoadBalancer IP, published by UniFi DNS (`layertwo.dev/publish: internal`) as `1.rns.layertwo.dev` |
| Propagation node | `lxmd`, a Reticulum client that dials the `rnsd` ClusterIP and stores LXMF messages for peers that are offline |
| Identity / IFAC | Identities in the SOPS Secrets `secrets-rnsd` / `secrets-lxmd`; both pods read the IFAC passphrase from `secrets-rnsd` and render it into their config at start-up |

Manifests: `clusters/home/apps/cloud/reticulum/`. Container image: `ghcr.io/layertwo/reticulum`,
built by `.github/workflows/reticulum-docker-image.yml` and pinned here by digest.

## Reaching it

Point a Reticulum client at `1.rns.layertwo.dev` port `4242` and give it the IFAC network name and
passphrase from `secrets-rnsd` (out of band; never in git). That name is LAN-only: it resolves
through UniFi DNS to the private LoadBalancer IP. From the internet, connect to the WAN IP on
`4242` instead — there is no public DNS record, because Cloudflare's proxy cannot carry raw TCP
and an unproxied record would have to follow the WAN IP by DDNS.

## Operations

- **No probes and no Gatus TCP check, on purpose.** A TCP connect-and-close looks like flapping to
  the Backbone interface, which bans the source IP. `rnsd` exits on interface errors, so a kubelet
  restart covers liveness. Do not add a TCP probe or health check to these pods.
- **No PVCs.** `rnsd`'s state is a regenerable cache. `lxmd`'s message store is `emptyDir`, so
  messages queued for offline peers are lost when the pod restarts.
- **Image updates** are a digest bump in `rnsd/release.yml` and `lxmd/release.yml`; Renovate opens
  these. The digest must match what the image workflow publishes.
- **Secrets** are SOPS-encrypted with the repo age key; edit with `sops` only. Only identities and
  the IFAC passphrase (`ifac-passphrase` in `secrets-rnsd`) are secret; the config files are
  ConfigMaps. Reticulum config takes no environment variables, so each pod's start-up command
  replaces a `__IFAC_PASSPHRASE__` placeholder and refuses to start if it is missing.
- **The WAN forward is declarative.** `reticulum-lb` carries
  `unifi-port-forward.fiskhe.st/mapping: "rns"`, so the `unifi-port-forward` controller opens WAN
  TCP 4242 to the Service's current MetalLB IP and follows it if it changes. No router step, and
  no `metallb.io/loadBalancerIPs` pin is needed for the forward to keep working.

## Troubleshooting

| Symptom | Cause |
|---|---|
| Peers cannot reach the transport node from outside | The `unifi-port-forward` rule is missing or stale: check the `unifi-port-forward.fiskhe.st/mapping` annotation on `reticulum-lb` and the controller's logs |
| Peers connect but are rejected | IFAC network name / passphrase does not match `secrets-rnsd` |
| `rnsd` pod restarts repeatedly | It exits on interface errors (`panic_on_interface_error = yes`); check its logs and the mounted config |
| Queued LXMF messages disappear | Expected: `lxmd`'s store is `emptyDir`, not a PVC |
