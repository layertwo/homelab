# Runner Ubuntu image

The Forgejo runner runs each job in a container. `ghcr.io/layertwo/runner-ubuntu` is
`ghcr.io/catthehacker/ubuntu:act-24.04` (the minimal act image, jobs run as root) plus the tools
workflows in this repo expect.

## Labels

Workflows pick it with `runs-on`:

| label | tracks |
|---|---|
| `ubuntu-latest` | `ghcr.io/layertwo/runner-ubuntu:1` |
| `ubuntu-24.04` | `ghcr.io/layertwo/runner-ubuntu:1` |
| `ubuntu-24.04-v1` | the same `:1` tag, frozen by name — add `-v2` and bump the workflow's `IMAGE_VERSION` before changing tools |

Labels are written by the `register` init container in
`clusters/home/apps/development/forgejo/runner/release.yml`, so adding one means editing that `sed`
and restarting the statefulset.

## Contents

awscli v2, kubectl (pinned to the cluster minor), helm 3, yq. Base already provides git, curl, jq,
python3, pip3, node, and the build toolchain.

## Changing it

Edit `containers/runner-ubuntu/Dockerfile`; the base and each tool version carry a `# renovate:`
annotation, so Renovate opens the bumps. Merging to `mainline` rebuilds and pushes `:1` — the
runner picks it up after the next `docker pull`, which the prune container's 72h window bounds.

For a tool needed by one workflow, install it in the job instead of extending the image.
