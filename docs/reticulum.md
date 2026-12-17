# Reticulum

A [Reticulum](https://reticulum.network/) presence: a **transport node** (`rnsd`) and an **LXMF
propagation node** (`lxmd`), reachable at `1.rns.layertwo.dev:4242`. Reticulum is not HTTP, so it
does not go through Traefik; the transport node is served directly by a MetalLB LoadBalancer on
the `external` pool.

## How it works

| Piece | Where |
|---|---|
| Transport node | `rnsd`, namespace `reticulum`, listening on TCP 4242 with an IFAC-protected Backbone interface |
| Public entry point | MetalLB LoadBalancer `reticulum` (`external` pool), named by a grey CNAME to `ip.layertwo.dev`; the WAN forward on TCP 4242 is declared by the `unifi-port-forward.fiskhe.st/mapping` annotation |
| DNS | `1.rns.layertwo.dev` is an unproxied record: Cloudflare's proxy cannot carry raw TCP, so it points at `ip.layertwo.dev`, which follows the WAN IP |
| Propagation node | `lxmd`, a Reticulum client that dials the `rnsd` Service and stores LXMF messages for peers that are offline |
| Identity / IFAC | Identities in the SOPS Secrets `secrets-rnsd` / `secrets-lxmd`; both pods read the IFAC passphrase from `secrets-rnsd` and render it into their config at start-up |

Manifests: `clusters/home/apps/cloud/reticulum/`. Container image: `ghcr.io/layertwo/reticulum`,
built by `.github/workflows/reticulum-docker-image.yml` and pinned here by digest.

## Reaching it

Point a Reticulum client at `1.rns.layertwo.dev` port `4242` and give it the IFAC network name and
passphrase from `secrets-rnsd` (out of band; never in git). The name resolves to the WAN IP
everywhere, including on the LAN, where the traffic loops back through the router. To stay on the
LAN, dial the Service's MetalLB IP directly.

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
- **The WAN forward is declarative.** `reticulum` carries
  `unifi-port-forward.fiskhe.st/mapping: "rns"`, so the `unifi-port-forward` controller opens WAN
  TCP 4242 to the Service's current MetalLB IP and follows it if it changes. No router step, and
  no `metallb.io/loadBalancerIPs` pin is needed for the forward to keep working.

## Troubleshooting

| Symptom | Cause |
|---|---|
| Peers cannot reach the transport node from outside | The `unifi-port-forward` rule is missing or stale: check the `unifi-port-forward.fiskhe.st/mapping` annotation on `reticulum` and the controller's logs |
| Peers connect but are rejected | IFAC network name / passphrase does not match `secrets-rnsd` |
| `rnsd` pod restarts repeatedly | It exits on interface errors (`panic_on_interface_error = yes`); check its logs and the mounted config |
| Queued LXMF messages disappear | Expected: `lxmd`'s store is `emptyDir`, not a PVC |
