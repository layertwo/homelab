# Homelab Documentation

This directory contains detailed documentation for the various components of the homelab.

## Overview

The homelab is a GitOps-managed Kubernetes cluster built with K3S, Flux CD, and a variety of self-hosted applications. This documentation provides detailed information about the different components of the homelab.

## Documentation Structure

- [Networking](networking.md): Details about the networking setup, including MetalLB, Traefik, and DNS configuration
- [Storage](storage.md): Information about the storage setup, including Democratic CSI NFS (`sunbeam-nfs-csi`, default), plus backup strategy
- [Media Stack](media-stack.md): Documentation for the media management applications, including Sonarr, Radarr, and Jellyfin
- [Home Automation](home-automation.md): Details about the home automation setup, now largely moved off-cluster; the cluster only provides a thin passthrough to an external Home Assistant host
- [Monitoring](monitoring.md): Information about the monitoring stack, including Gatus health checking and its PostgreSQL backend
- [Authentication](authentication.md): Documentation for the authentication setup using Pocket ID
- [Marimohub](marimohub.md): Personal marimo workspace, Pocket ID access, R2 state, and kernel limitations
- [Tunnels](tunnels.md): Self-hosted ngrok-style tunnels behind Pocket ID, reached at `*.w.tunnels.layertwo.dev`
- [step-ca](step-ca.md): Self-hosted CA issuing Pocket ID-backed short-lived SSH certificates
- [Stargate](stargate.md): One certificate-authenticated SSH gateway for every SSH service, with step-ca certificates and Pocket ID group policy
- [Reticulum](reticulum.md): Reticulum transport node and LXMF propagation node, reached over raw TCP at `1.rns.layertwo.dev` through MetalLB
- [Backup Strategy](backup-strategy.md): Details about the backup strategy, including VolSync, CloudNative PG backups, and Cloudflare R2
- [Forgejo SSH](forgejo-ssh.md): Pocket ID-backed short-lived SSH certificates for Git, reached through the gateway
- [Runner Ubuntu image](runner-ubuntu.md): Job image for the Forgejo runner, its labels, and what it adds to the catthehacker base

Other core apps without dedicated docs pages yet:

- **Immich** (photo/video management) — deployed under `clusters/home/apps/immich`
- **Garage** (S3-compatible object storage, hosted on TrueNAS) — deployed under `clusters/home/apps/cloud/garage`, which has its own [README](../clusters/home/apps/cloud/garage/README.md)

## Getting Started

If you're new to the homelab, start with the main [README.md](../README.md) in the root directory for an overview of the entire project. Then, explore the specific documentation for the components you're interested in.

## Contributing

If you'd like to contribute to the documentation, please follow these guidelines:

1. Use Markdown for all documentation
2. Follow the existing structure and style
3. Include detailed information about configuration, networking, storage, and troubleshooting
4. Add diagrams where appropriate to visualize complex setups

## Troubleshooting

Each component's documentation includes a troubleshooting section with common issues and solutions. If you encounter an issue that's not covered in the documentation, please consider adding it to help others in the future.
