# Homelab

A GitOps-managed Kubernetes homelab built with K3S, Flux CD, and a variety of self-hosted applications.

## Overview

This repository contains the configuration for a complete homelab infrastructure based on Kubernetes. It uses a GitOps approach with Flux CD to manage deployments, ensuring that the cluster state always matches what's defined in this repository.

The homelab includes:
- Media management (Sonarr, Radarr, Jellyfin, qBittorrent, Bazarr, Prowlarr, Recyclarr)
- Home automation (Home Assistant — runs on an external host, cluster only provides a thin passthrough)
- Photo management (Immich)
- File sync (Nextcloud)
- Cloud storage (Garage S3, hosted as a TrueNAS app)
- TAK server (CloudTAK)
- Mesh networking (Reticulum transport node + LXMF propagation node)
- Git hosting & CI/CD (Forgejo)
- Password management (Vaultwarden)
- AI chat, agents and scheduled jobs (Ollama, KiroCrew, Umpteenth)
- Authentication/SSO (Pocket ID), plus step-ca for SSH certificates
- Tunnels (self-hosted, behind Pocket ID)
- Monitoring (Gatus)

> **For AI Agents**: See [AGENTS.md](AGENTS.md) for comprehensive context including project structure, technology stack, and development workflows.

## Architecture

### Cluster Setup

The homelab runs on a K3S Kubernetes cluster with four nodes, all of them control planes. The control-plane VIP is `172.31.0.19` (kube-vip).

```
node1.layertwo.dev   (172.31.0.10)
node2.layertwo.dev   (172.31.0.11)
node3.layertwo.dev   (172.31.0.12)
node-nv1.layertwo.dev (172.31.0.18)  — GPU node
```

### Network Architecture

The network is managed by:
- **MetalLB**: Provides load balancing with two IP pools:
  - Internal pool: 172.31.0.20-172.31.0.29
  - External pool: 172.31.0.30-172.31.0.39

- **Traefik**: Serves as the ingress controller with two instances:
  - Internal Traefik (172.31.0.20): For internal services
  - External Traefik (172.31.0.30): For external access with TLS configuration

- **External DNS**: Two instances manage DNS automatically — `external-dns-cloudflare` publishes external-class records to Cloudflare, and `external-dns-unifi` publishes internal-class records (`layertwo.dev`) to the UniFi gateway

- **Cloudflare DDNS**: Custom container that updates Cloudflare DNS records with the current external IP

### Storage Architecture

Storage is provided by:
- **Democratic CSI**: Connects to TrueNAS (sunbeam.layertwo.dev) for NFS storage (`sunbeam-nfs-csi`, RWX, the default class)
- **local-path**: Node-local disk, used for Ollama's models, which are re-downloadable

### Backup Strategy

Backups are stored in Cloudflare R2 (S3-compatible storage) with dedicated buckets:
- `layertwo-dev-volsync`: Snapshots of persistent volumes (currently Immich's library)
- `layertwo-dev-cloudnativepg`: CloudNative PG base backups and WAL

## Components

### Kubernetes Infrastructure

- **K3S**: Lightweight Kubernetes distribution
- **Flux CD**: GitOps controller that ensures the cluster state matches the repository
- **SOPS**: Secrets management with encryption
- **VolSync**: Persistent volume backup and restore
- **Democratic CSI**: CSI driver for TrueNAS NFS storage
- **System Upgrade Controller**: Manages K3S upgrades

### Networking Components

- **Traefik**: Ingress controller with internal and external instances
- **MetalLB**: Load balancer for Kubernetes services
- **External DNS**: Automatic DNS management
- **Cloudflare DDNS**: Dynamic DNS updater
- **Tunnels**: Self-hosted tunnels, with Pocket ID gating every published site
- **SSH jump host**: SSH access to Forgejo, using step-ca certificates

### Storage Components

- **Democratic CSI**: CSI driver for TrueNAS NFS storage
- **CloudNative PG**: PostgreSQL operator

### Security Components

- **Cert Manager**: Automatic TLS certificate management
- **Pocket ID**: Lightweight OIDC provider for SSO
- **step-ca**: SSH certificate authority, with Pocket ID as the identity source

### Monitoring Components

- **Gatus**: Service health checking and uptime monitoring
- **Goldilocks**: VPA recommendations for workloads

## Applications

### Media Management

- **Sonarr**: TV show management
- **Radarr**: Movie management
- **Bazarr**: Subtitle management
- **Prowlarr**: Indexer management
- **qBittorrent**: Download client
- **Jellyfin**: Media server
- **Recyclarr**: Configuration management for *arr apps

### Home Automation

- **Home Assistant**: Runs on an external host; this repo only wires a Service and IngressRoute to it
- MQTT, Zigbee2MQTT and Z-Wave JS UI run on that same host, not in the cluster

### Photo Management

- **Immich**: Self-hosted photo and video backup solution

### Cloud Services

- **Garage**: S3-compatible object storage, hosted as a TrueNAS app (the in-cluster directory only holds the IngressRoute/cert/Service pointer)
- **Nextcloud**: File sync and share, with S3 primary storage in Garage
- **Website**: Static site serving layertwo.dev
- **Ollama**: Local LLM model server, GPU-accelerated on the RTX 2080
- **KiroCrew**: Web UI for running opencode agents
- **Tududi**: Task management
- **Umpteenth**: Scheduled agent jobs, each run in a disposable sandbox

### TAK Server

- **CloudTAK**: Browser-based TAK (Team Awareness Kit) client and media streaming server

### Development

- **Forgejo**: Self-hosted git service with CI/CD via Forgejo Actions runners

### Password Management

- **Vaultwarden**: Self-hosted password manager (Bitwarden-compatible)

### Authentication

- **Pocket ID**: Lightweight OIDC provider

## Custom Containers

### cloudflare-ddns

A Python script that updates DNS records on Cloudflare dynamically. It retrieves the external IP address of the machine it's running on and updates the specified DNS record accordingly.

### oidc-saml-bridge

Bridges an OpenID Connect (OIDC) identity provider to SAML 2.0 service providers, connecting Pocket ID to AWS IAM Identity Center (which only supports SAML 2.0 for external identity providers).

### reticulum

Runtime image for `rnsd` (Reticulum transport node) and `lxmd` (LXMF propagation node), used by `clusters/home/apps/cloud/reticulum/`.

### ssh-jump

Alpine and OpenSSH image for the SSH jump host: a `jump` account, a name mapper and an `AuthorizedPrincipalsCommand`, so a step-ca certificate can reach Forgejo.

## Setup and Bootstrap

### K3S Installation

The bootstrap directory contains utilities for setting up the K3S cluster:

1. Install k3sup:
```bash
curl -sLS https://get.k3sup.dev | sh
sudo cp k3sup /usr/local/bin/k3sup
```

2. Create a k3sup plan using the devices.json file:
```bash
k3sup plan \
  devices.json \
  --user $USER \
  --servers 4 \
  --server-k3s-extra-args "--disable=traefik,servicelb" \
  --tls-san "172.31.0.10,172.31.0.11,172.31.0.12,172.31.0.18,172.31.0.19" \
  --ssh-key "~/.ssh/id_ed25519" \
  --background > bootstrap.sh
```

3. Execute the bootstrap script to set up the K3S cluster.

### Flux CD Setup

After the K3S cluster is running, Flux CD is installed to manage the GitOps workflow. Flux CD synchronizes the cluster state with this repository, ensuring that all applications and configurations are deployed as defined.

## Cloud Infrastructure

### DNS Management

- **Cloudflare**: DNS management with automatic updates via External DNS and Cloudflare DDNS

## Documentation

Detailed documentation for the various components of the homelab can be found in the [docs](docs) directory:

- [Networking](docs/networking.md): Details about the networking setup
- [Tunnels](docs/tunnels.md): Self-hosted tunnels and the Pocket ID login gate
- [Storage](docs/storage.md): Information about the storage setup
- [Media Stack](docs/media-stack.md): Documentation for the media management applications
- [Home Automation](docs/home-automation.md): Details about the home automation setup
- [Monitoring](docs/monitoring.md): Information about the monitoring stack
- [Authentication](docs/authentication.md): Documentation for the authentication setup
- [Step CA](docs/step-ca.md): SSH certificates issued through Pocket ID
- [Forgejo SSH](docs/forgejo-ssh.md): SSH access to Forgejo
- [SSH Jump Host](docs/ssh-jump.md): The jump host between clients and Forgejo
- [Backup Strategy](docs/backup-strategy.md): Details about the backup strategy

## License

This project is licensed under the terms of the LICENSE file included in the repository.
