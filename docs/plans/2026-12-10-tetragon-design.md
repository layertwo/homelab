# Tetragon - Design

## Overview

Run Tetragon (eBPF runtime observability) on the homelab cluster, managed by Flux like every other
app. Observe only: no enforcement policies, no Prometheus, no log pipeline or long-term retention.
Events are read live from the agent's stdout export.

## Goals

- See what executes in the cluster with pod, namespace and (optionally) capability context.
- Reuse the existing pattern: `HelmRepository` in `flux-system`, `HelmRelease` in `kube-system`.
- Nothing new to operate: no collector, no storage, no secrets.

## Non-goals

- Blocking or killing processes (no `TracingPolicy` in `Enforce` mode).
- Shipping events off the node, retention beyond kubelet log rotation, or alerting.
- Metrics scraping: the cluster has no Prometheus, so the chart's metrics endpoints stay off.

## Constraints

- Nodes are Ubuntu 24.04, kernel 7.0.0-44, amd64, k3s v1.37.3. BTF is present, so the default
  CO-RE path works; no `btf` override.
- The agent is a privileged DaemonSet on `hostNetwork` with `SYS_ADMIN`/`SYS_PTRACE`; this is
  inherent to eBPF and must run on every node, control planes included.
- k3s containerd socket is `/run/k3s/containerd/containerd.sock`, not the standard path.

## Approaches

| | What you get | Cost | Verdict |
|---|---|---|---|
| A. Chart only, stdout export | Live events via `kubectl logs` / `tetra` in the agent container | 2 files | **Chosen** |
| B. A + enforcement policies | Runtime blocking | 1-2 files, but a wrong policy kills real workloads | Rejected: no threat model that needs blocking today |
| C. A + retained events (node JSON files or Vector to Garage) | An audit trail readable weeks later | New component, secrets, another failure mode | Rejected for now; revisit once there is something specific to search for |

## Decisions

- Chart `tetragon` from HelmRepository `cilium`, pinned `1.8.0`, namespace `kube-system`
  (chart default, matches the existing kube-system apps).
- `tetragon.prometheus.enabled: false` and `tetragonOperator.prometheus.enabled: false`: nothing
  scrapes, and the agent listens on `hostNetwork`, so the port would be exposed for nothing.
- gRPC keeps its default unix socket (`/var/run/tetragon/tetragon.sock`); no TCP listener, no TLS
  scaffolding.
- Export lists left at chart defaults: exec/kprobe/uprobe events out, kube-system and health checks
  out. `export.mode: stdout`, so events land in the `export-stdout` sidecar log.
- `tetragon.enableProcessCred: true` so exec events carry UID/capabilities; that is what makes a
  privileged exec visible without writing a policy.
- Requests only, no memory limit: an OOM-killed security agent stops collecting silently.
- CRI stays off unless events come back without pod metadata; then
  `tetragon.cri.enabled: true` with `socketHostPath: /run/k3s/containerd/containerd.sock`.

## Files

```
clusters/home/apps/charts/helm/cilium.yml              # HelmRepository cilium
clusters/home/apps/kube-system/tetragon/release.yml    # HelmRelease tetragon
```

No `kustomization.yml`: Flux auto-detects the tree, as it does for `kube-system/descheduler/`.

## Verification

- `flux reconcile kustomization apps`, then `kubectl -n kube-system rollout status ds/tetragon`:
  4 agent pods, one per node.
- `kubectl -n kube-system logs ds/tetragon -c export-stdout | tail`: events with non-empty
  `namespace` and `pod` fields. Empty ones mean CRI needs the k3s socket path.
- `kubectl -n kube-system exec ds/tetragon -c tetragon -- tetra getevents -o compact` shows a live
  exec while running `kubectl exec` against an app pod.

## Risks

- Privileged DaemonSet on all nodes; the blast radius of a Tetragon bug is the node.
- Events live only in kubelet-rotated pod logs, so there is no history after a few days and no
  alerting. This is accepted for the first iteration.
