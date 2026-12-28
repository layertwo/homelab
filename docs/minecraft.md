# Minecraft

A Paper server in the `games` namespace, run from the `itzg/minecraft` chart
(`clusters/home/apps/games/minecraft/release.yml`), fronted by `mc-router` from the `itzg/mc-router`
chart (`clusters/home/apps/games/mc-router/release.yml`).

## Exposure

Minecraft speaks a raw TCP protocol, so nothing here goes through Traefik. Two Services are
involved:

- `mc-router` is a `LoadBalancer` on the external MetalLB pool with **no**
  `unifi-port-forward.fiskhe.st/mapping`, so no WAN rule exists and the `172.31.0.30–.39` address is
  LAN-only. It carries `external-dns.kubernetes.io/hostname: mc.layertwo.dev` plus
  `layertwo.dev/publish: "internal"`, so only the UniFi ExternalDNS instance publishes it; the
  Cloudflare one filters on `external`/`all` and ignores it. Publishing to the internet is adding
  `unifi-port-forward.fiskhe.st/mapping: "minecraft"` and changing publish to `external` (or `all`).
- `minecraft` is a plain `ClusterIP`, annotated `mc-router.itzg.me/defaultServer: "true"`. That
  annotation is how mc-router finds it: it watches Services and routes each connection by the
  hostname in the Minecraft handshake. `defaultServer` means "send anything unmatched here", so
  players can still connect by IP.

To test from a LAN machine, connect to `mc.layertwo.dev`, which the UniFi ExternalDNS instance points
at the router's VIP, or to whatever address `kubectl get svc -n games mc-router` reports. The
handshake hostname is then that name or IP, which matches no route, so it falls through to
`defaultServer`.

Once published, players connect to TCPShield's public IP, which forwards to the router's Service, so
`mc.layertwo.dev` stays a LAN-only name: the public name, if any, is configured at TCPShield.

Adding a second server means adding a Service with `mc-router.itzg.me/externalServerName` set to the
hostname players will type, and then that hostname is required — a bare IP can only ever reach the
`defaultServer`.

## TCPShield

The backend set points at the DDNS hostname on port 25565 (the WAN address is dynamic). Real
player IPs require either the TCPShield plugin or PROXY protocol on both ends:

- TCPShield: enable `proxy-protocol` on the backend set.
- Paper: `proxy-protocol: true` under `proxies` in `paper-global.yml`.

Without one of them every player appears to come from a TCPShield proxy address. Note that
mc-router can only *send* PROXY protocol (`minecraftRouter.useProxyProtocol`), not consume it, so
the TCPShield header has to be handled by the plugin rather than passed through the router.

**The source allowlist is not managed by this repository.** A UniFi firewall rule restricts WAN
25565 to TCPShield's published proxy ranges. Editing the Services or recreating them does not
change that rule, and TCPShield changing its ranges will silently stop players connecting.

## Idle shutdown

`mc-router` stops the server when nobody is connected and starts it again on the next connection, so
an idle world costs nothing.

- The router runs with `minecraftRouter.autoScale.up` and `.down` enabled, `after: 10m`.
- The server is a `StatefulSet` (`workloadAsStatefulSet: true`) whose name matches its Service, and
  `autoscaled: true` leaves `replicas` out of the manifest so a scale-to-zero is not undone by the
  next Helm upgrade. That name match is what `mc-router` looks for.
- `mc-router` patches StatefulSets; the chart only grants Services, so `rbac.yml` adds the rest.
- `mc-router.itzg.me/autoScaleWaitTimeout: 5m` on the Service holds the player's login while a cold
  pod loads the world from NFS. The default is 60 seconds.
- Scaling to zero terminates the pod, so `terminationGracePeriodSeconds: 120` gives the server time
  to save first.

## Access

The whitelist holds `layertwo` and so does the op list, both set in `release.yml`. Setting
`WHITELIST` turns enforcement on, and `EXISTING_WHITELIST_FILE: synchronize` keeps `whitelist.json`
in step with that value — so `/whitelist add` in game is undone at the next restart. Add players in
the release file instead. Ops behave differently: the image merges by default, so in-game op changes
survive.

## Storage and operations

- World data is a 20Gi PVC (`minecraft-datadir`) on `sunbeam-nfs-csi`, retained when the release is
  removed. Point `persistence.dataDir.existingClaim` at it if the release is ever recreated under a
  different name.
- One replica, so there is never a second writer on the world. Every config change is downtime.
- `minecraftServer.memory` is the JVM heap; the container limit is 1Gi above it for JVM overhead.
  Raising the heap means raising both.
- The startup probe allows 10 minutes for the first boot's jar download and world generation, and
  holds the liveness probe off until it passes.
- The chart creates `Secret/minecraft-rcon` even with RCON disabled, and nothing reads it yet.
- Backups are not configured. The chart's `mcbackup` sidecar can write tar to a PVC or restic to R2,
  with `backupOnTerminate` for a final save on shutdown, but it saves through RCON, so it needs
  `minecraftServer.rcon.enabled` and that password set.
