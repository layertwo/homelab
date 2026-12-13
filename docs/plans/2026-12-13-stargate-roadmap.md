# Stargate roadmap

Open work on the SSH gateway. Current behaviour is in [stargate](../stargate.md).

## Pre-auth logging and rate limiting

Stargate only logs after a certificate authenticates: a connection with no valid certificate is
refused and leaves no log line, which `ssh -o PubkeyAuthentication=no` confirms. The old OpenSSH
jump logged those attempts and banned the sources (`PerSourcePenalties`, CrowdSec).

- Log handshake and authentication failures with the remote address.
- Add a per-source failure counter with a short ban window, so the gateway itself absorbs scans.

Neither exists yet, so nothing downstream can act on brute-force traffic.

## CrowdSec parsing

Once failures are logged, feed the pod's stdout to the agent in `traefik-system`:

- Acquisition: `namespace: ssh-jump`, `podName: stargate-*`, `poll_without_inotify: true`.
- `config.parsers.s01-parse` grok that turns a decision line into `meta.source_ip` and
  `meta.log_type`.
- A `leaky` scenario keyed on `source_ip`.

The parser must skip `reason: "target connect failed"`: that deny fires whenever a destination's
backends are down, so counting it bans the gateway's own users. Log fields are JSON with a fixed
order per call site; a parser matching on order breaks silently if that order changes.

## Pocket ID is in the path of every connection

Each connection queries `/api/admin/users?search={principal}`; a Pocket ID outage, or a slow
database, denies all SSH and git. Consider a short group-lookup cache (tens of seconds) so a
directory blip does not close the gateway.

## Image source

The image is `code.layertwo.dev/lucas/stargate`, served by Forgejo. A Forgejo outage plus a
reschedule onto a node without the cached image leaves no gateway. Mirror it to a registry that
does not depend on the cluster it protects.

## Endpoint names

`ssh.layertwo.dev` and `stargate.layertwo.dev` both reach the gateway. Drop the old name once no
client config references it.
