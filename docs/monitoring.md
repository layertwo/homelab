# Monitoring Stack

This document provides detailed information about the monitoring stack in the homelab.

## Overview

Gatus provides service health checks, and Goldilocks provides resource
recommendations. Grafana, VictoriaMetrics, VictoriaLogs, and Alloy now have
GitOps manifests, initially **suspended pending provisioning and validation**.
See [Observability operations](observability.md) for the enablement gates,
credentials, ingestion examples, backups, and recovery procedure.

## Architecture

The monitoring stack follows the following workflow:

1. **Gatus** performs health checks on services at regular intervals
2. Health check results are stored in a PostgreSQL database
3. The Gatus dashboard displays service status and history
4. Alerts are sent when services become unhealthy

## Components

### Grafana / Victoria stack (staged)

- **Grafana:** two frontend replicas at `grafana.layertwo.dev`, internal only,
  owner-only Pocket ID login, and one shared CloudNativePG database.
- **VictoriaMetrics:** one metrics database and native scraper, with node
  exporter and kube-state-metrics. No Prometheus server or Thanos is deployed.
- **VictoriaLogs:** one searchable logs database, receiving pod logs, host
  journals, Kubernetes events, and external input through Alloy or authenticated
  HTTP APIs.
- **Persistence:** one NFS metrics dataset (20Gi, 90 days), one NFS log dataset
  (50Gi, 30 days), and 1Gi for Grafana's PostgreSQL settings. No local-path or
  iSCSI volumes; only the frontends are duplicated.
- **Backups:** initially suspended daily snapshot jobs to a dedicated Garage
  bucket, retaining seven completed sets. Garage is a backup destination, not
  the primary telemetry database. It shares the TrueNAS failure domain.

This is not end-to-end HA. A failed backend pauses collection/querying until
it recovers. A potentially live writer must be stopped/fenced before forced
replacement on the same NFS volume. Live NFS fault recovery and Garage restores
have not yet been verified.

### Gatus

Gatus is a health dashboard that checks the health of services and sends alerts when issues are detected.

#### Configuration

- **URL**: status.layertwo.dev
- **Storage**: PostgreSQL database
- **Authentication**: Dashboard login is gated behind Pocket ID OIDC (`security.oidc` in the Gatus HelmRelease, issuer `https://idp.layertwo.dev`)
- **Endpoints**:
  - Internal services
  - External services
  - APIs
- **Alerting**:
  - Pushover notifications

### Goldilocks

Goldilocks (Fairwinds) is a VPA-based dashboard that recommends CPU/memory requests and limits for workloads across the cluster.

- **URL**: goldilocks.layertwo.dev
- **Chart**: `goldilocks` v10.4.1 from the Fairwinds Helm repository
- **VPA**: enabled, used to generate the resource recommendations

## Storage

The monitoring stack uses persistent storage for data:

- **Gatus**: PostgreSQL database for storage (CloudNativePG cluster)
- **Grafana (staged)**: shared PostgreSQL settings, not a per-frontend data PVC
- **VictoriaMetrics / VictoriaLogs (staged)**: separate, single-writer NFS datasets

## Networking

- Gatus is exposed through the **external** Traefik instance at status.layertwo.dev
- Goldilocks is exposed through the **internal** Traefik instance at goldilocks.layertwo.dev

## Alerting

Gatus provides alerting capabilities to notify administrators when services become unhealthy:

### Alert Channels

- **Pushover**: Mobile notifications for service failures
- **Email**: Email notifications (if configured)
- **Webhook**: Integration with other systems (if configured)

## Dashboards

The Gatus dashboard provides visualization of service health and status:

- Service health status (up/down)
- Response time metrics
- Status history and status percentage
- Endpoint-specific details

## Maintenance

### Updating

The applications are updated automatically through Flux CD when new versions are available in the Helm repositories.

### Backup

- Gatus's PostgreSQL database has a Barman Cloud plugin ObjectStore and daily
  ScheduledBackup to R2; see `clusters/home/apps/monitoring/gatus/postgres/`.
- Grafana uses the same namespaced R2 ObjectStore with its own backup server
  identity. The telemetry backup jobs use application snapshots and Garage;
  see the [backup and restore acceptance procedure](observability.md#backups-and-restore-acceptance).

## Troubleshooting

### Gatus Issues

If Gatus is not performing health checks:

1. Check that Gatus is running and accessible
2. Verify that endpoints are configured correctly
3. Check that services are reachable
4. Check Gatus logs for errors
