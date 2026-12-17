# Reticulum - Design

## Overview

Run a [Reticulum](https://reticulum.network/) presence on the homelab: a **transport node**
(`rnsd`) reachable from the internet and LAN over raw TCP, and an **LXMF propagation node**
(`lxmd`) that stores messages for peers that are offline and forwards them when the peer
reappears. Both run in the `reticulum` namespace as separate single-replica Deployments.

- `rnsd` owns an IFAC-protected `BackboneInterface` on port 4242 and acts as the entry point.
- `lxmd` is a Reticulum client of the same instance; it dials the `rnsd` ClusterIP for transport.
- Node identities and the IFAC passphrase live in SOPS-encrypted Secrets. No PVCs, no probes.

## Decisions

- **Raw TCP 4242 over a MetalLB LoadBalancer, not HTTP.** Reticulum is not HTTP; Traefik cannot
  carry it. The service uses the `external` MetalLB pool and is published to the LAN as
  `1.rns.layertwo.dev`.
- **`externalTrafficPolicy: Local`.** The Backbone interface has a fast-flapping guard that bans
  a source IP after repeated short-lived connections. With `Cluster` policy every client would
  be SNATed to a single node IP and one flapping client could ban that IP for everyone; `Local`
  preserves real client IPs.
- **No liveness/readiness/startup probes.** A TCP probe is a connect-and-close, which looks like
  flapping and can trip the same ban. `rnsd` exits on interface error (`panic_on_interface_error
  = yes` in its config), so a kubelet restart covers liveness. There is deliberately no Gatus TCP
  check for the same reason.
- **One image, two commands.** `rnsd` and `lxmd` come from the same image
  (`ghcr.io/layertwo/reticulum`); `lxmd` overrides the entrypoint command. The image is built by
  `.github/workflows/reticulum-docker-image.yml` and tagged with the pinned Reticulum version
  (`1.6.2`), which is pinned here by digest (`1.6.2@sha256:...`) so a rebuild cannot silently
  change the deployed runtime.
- **Namespace/service naming.** The namespace is `reticulum` and the ClusterIP Service is
  force-renamed to the bare name `reticulum`, so `lxmd`'s configured remote
  `reticulum.reticulum.svc.cluster.local` resolves. app-template would otherwise name it
  `<release>-main`.
- **SOPS/age for the secrets, ConfigMaps for the config.** The transport identity, the LXMF
  identity and the IFAC passphrase are encrypted with the repo age key. The config files are
  ConfigMaps holding a `__IFAC_PASSPHRASE__` placeholder: Reticulum config takes no environment
  variables, so each pod renders the passphrase into a copy at start-up.
- **`emptyDir` only, no PVCs.** Everything `rnsd` writes is a regenerable cache. `lxmd`'s message
  store is `emptyDir` too: queued messages for offline devices are lost on a pod restart. Swap
  the `lxmd` volume for a PVC if that ever matters.
- **Hardened pods.** Non-root (`1000:1000`), read-only root filesystem, all capabilities dropped,
  `RuntimeDefault` seccomp, no service-account token. Secret files are mounted mode `0440`
  (root:1000, group-readable).

## Directory Structure

```
clusters/home/apps/cloud/reticulum/
├── namespace.yml
├── kustomization.yml
├── rnsd/
│   ├── kustomization.yml
│   ├── configmap.yml          # rnsd config, passphrase placeholder
│   ├── release.yml            # HelmRelease "reticulum": rnsd + ClusterIP + LoadBalancer
│   └── secrets-rnsd.sops.yml  # transport_identity, ifac-passphrase
└── lxmd/
    ├── kustomization.yml
    ├── configmap.yml          # propagation + lxmf + logging, client rns config
    ├── release.yml            # HelmRelease "lxmd": propagation node
    └── secrets-lxmd.sops.yml  # identity

containers/reticulum/          # shared rnsd/lxmd image (uv, rns, lxmf)
.github/workflows/reticulum-docker-image.yml
```

## rnsd (transport node)

- Image: `ghcr.io/layertwo/reticulum`, whose entrypoint is replaced by a start-up command that
  renders `/config-src/config` (ConfigMap `rnsd-config`) into `/config/config` and then execs
  `rnsd --config /config`. The IFAC passphrase comes from the `secrets-rnsd` key
  `ifac-passphrase`; the render fails the pod if the placeholder is missing or left behind.
- Transport identity at `/config/storage/transport_identity` from the Secret. A separate
  `emptyDir` is mounted at `/config/storage` so the directory is created with the pod's `fsGroup`
  and is writable before the identity file lands there.
- Exposes two Services: a ClusterIP (`reticulum`, used by `lxmd`) and a LoadBalancer
  (`reticulum-lb`, external traffic), both on TCP 4242.
- `reticulum-lb` annotations: `metallb.io/address-pool: external`,
  `unifi-port-forward.fiskhe.st/mapping: rns` (WAN TCP 4242 follows the Service IP),
  `external-dns.alpha.kubernetes.io/hostname: 1.rns.layertwo.dev`, and
  `layertwo.dev/publish: internal` (UniFi only: its target is the private LB IP, and Cloudflare's
  proxy cannot carry raw TCP, so public peers dial the WAN IP).

## lxmd (propagation node)

- Same image, start-up command renders `/rns-src/config` into `/rns/config` and then execs
  `lxmd --config /lxmd --rnsconfig /rns`. The IFAC passphrase is the same `secrets-rnsd` key: one
  credential, one place to rotate it.
- Propagation is enabled in the ConfigMap (`[propagation] enable_node = yes`), not with a flag,
  so the config file remains the source of truth. `auth_required = no`: IFAC on the hub already
  decides who can reach the node.
- Mounts: `/lxmd` (`emptyDir`, message store), `/lxmd/config` (ConfigMap), `/rns`
  (`emptyDir`, client cache), `/rns-src/config` (ConfigMap `rns-config`), plus the identity from
  the `secrets-lxmd` Secret.

## Verification / Follow-ups

- Confirm `1.rns.layertwo.dev` resolves on the LAN to the LoadBalancer IP (UniFi DNS), and that the
  `unifi-port-forward` controller has opened WAN TCP 4242 to it. This hostname is deliberately
  absent from Cloudflare.
- Nothing here has been run on the cluster yet.
