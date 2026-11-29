# Homelab Storage

This document provides detailed information about the storage setup in the homelab.

## Overview

The homelab uses external NFS storage, backed by a centralized TrueNAS server, to provide persistent storage for applications.

## Storage Components

### Democratic CSI

Democratic CSI is used to connect to a TrueNAS server for NFS storage. This provides high-performance, centralized storage for applications that require it.

#### Configuration

- **TrueNAS Server**: sunbeam.layertwo.dev
- **Dataset Parent**: storage0/kubernetes/persistent-volume/nfs/volumes
- **Snapshots Dataset Parent**: storage0/kubernetes/persistent-volume/nfs/snapshots
- **Storage Class**: sunbeam-nfs-csi
- **Allowed Hosts** (applied at volume-creation time only — see the troubleshooting section
  before adding a node):
  - 172.31.0.10 (node1)
  - 172.31.0.11 (node2)
  - 172.31.0.12 (node3)
  - 172.31.0.18 (node-nv1)

#### Features

- Quota support for volumes
- Snapshot support
- NFS v4 with noatime option
- Permissions set to 0777 with UID/GID 3001

## Storage Classes

### sunbeam-nfs-csi (default)

- Provided by Democratic CSI
- Uses NFS protocol
- **Set as the default storage class.** Serves both RWX and RWO claims.
- Supports volume expansion
- Uses the following mount options:
  - noatime
  - nfsvers=4

### local-path

- Provided by the k3s built-in local-path provisioner
- Uses node-local storage (RWO only)
- Used sparingly, e.g. the `hermes` app PVC

## Backup Strategy

### VolSync

The VolSync operator is installed in the cluster, but it is not currently wired up to back up any persistent volumes — there are no `ReplicationSource` or `ReplicationDestination` resources defined anywhere in the repo. No off-site PVC backups are currently running.

### CloudNative PG Backups

Every CloudNative PG cluster backs up to Cloudflare R2 through the Barman Cloud plugin, with a `ScheduledBackup`.

#### Configuration

- **Bucket**: layertwo-dev-cloudnativepg
- **Configured clusters**: all of them (`cnpg-immich`, `cnpg-umpteenth`, `cnpg-vaultwarden`, `cnpg-pocket-id`, `cnpg-forgejo`, `cnpg-nextcloud`, `cnpg-cloudtak`, `cnpg-tududi`, `cnpg-gatus`, `cnpg-tunnels`, `cnpg-sonarr`, `cnpg-radarr`, `cnpg-bazarr`, `cnpg-prowlarr`) — daily base backup, 30d retention
- Details: [backup-strategy.md](backup-strategy.md)

## Storage Considerations

### Performance

- Use NFS storage for applications that require high performance or large storage capacity

### Backup

- Critical databases should be backed up using CloudNative PG backups; VolSync is installed but not currently configured to back up any PVCs
- Consider the backup schedule and retention based on the importance of the data

### Monitoring

- Monitor storage usage to prevent running out of space
- Monitor backup jobs to ensure they are completing successfully

## Troubleshooting

### Volume Provisioning Issues

If volumes are not being provisioned:

1. Check that the storage class exists and is configured correctly
2. Verify that the PVC is using the correct storage class
3. Check the logs of the CSI provisioner (democratic-csi)

### NFS `access denied by server` on a newly added node

**Symptom:** a pod scheduled onto a new node hangs in `ContainerCreating` with
`MountVolume.SetUp failed ... mount.nfs: access denied by server`, for both democratic-csi
PVCs and hand-made shares like `/mnt/storage0/media`. Everything works on the older nodes.

**Cause:** every TrueNAS NFS share carries a host ACL, and the new node's IP is not in it.

**The trap:** adding the node to `nfs.shareAllowedHosts` in
`clusters/home/apps/kube-system/democratic-csi/release.yml` is **not sufficient**. That list
is stamped onto each export at volume-creation time and never revisited — it only affects
volumes provisioned *afterwards*. Existing shares keep whatever list was current when they
were created. Evidence from 2026-08-23: `172.31.0.41` was present in the chart values and in
only 28 of 57 live shares, split exactly along creation date.

Hand-made shares such as `/mnt/storage0/media` are not managed by democratic-csi at all and
never pick up chart changes.

**Fix:** edit the chart values *and* backfill existing shares:

```
TRUENAS_API_KEY=... ./bootstrap/fix-nfs-share-hosts.py          # dry run
TRUENAS_API_KEY=... ./bootstrap/fix-nfs-share-hosts.py --apply
```

The script reconciles every share to the `NODE_IPS` list — adding missing entries and
removing stale ones. Keep `NODE_IPS` in sync with the chart. Removing decommissioned hosts
matters: a freed address handed out by DHCP would inherit mount access to every share.

Each `PUT` triggers an export reload, so a full run takes a few minutes; existing mounts
survive it, but expect the possibility of a brief stall.

### Backup Issues

If backups are failing:

1. Check that the backup credentials are correct
2. Verify that the backup destination is accessible
3. Check the logs of the backup job
