"""Create and clean up VictoriaLogs snapshots without touching live partitions."""

import argparse
import json
import os
import re
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def validated_snapshot(path: str, root: Path) -> Path:
    if not isinstance(path, str) or any(char in path for char in "\n\r\t\x00"):
        raise ValueError("invalid snapshot path")
    candidate = Path(path)
    if not candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("snapshot path must be absolute without traversal")
    resolved = candidate.resolve()
    try:
        parts = resolved.relative_to(root.resolve()).parts
    except ValueError as error:
        raise ValueError("snapshot escapes storage root") from error
    if (
        len(parts) != 4
        or parts[0] != "partitions"
        or parts[2] != "snapshots"
        or not re.fullmatch(r"\d{8}", parts[1])
        or not re.fullmatch(r"[A-Za-z0-9_-]+", parts[3])
    ):
        raise ValueError("path is not an immutable partition snapshot")
    return resolved


def post(url):
    with urlopen(Request(url, data=b"", method="POST"), timeout=120) as response:
        body = response.read()
    result = json.loads(body) if body else None
    if isinstance(result, dict) and (result.get("error") or result.get("status") == "error"):
        raise ValueError("snapshot API returned an error")
    return result


def create_snapshots(url, root, work, run_id):
    if not re.fullmatch(r"logs-backup-\d+", run_id):
        raise ValueError("invalid log backup run ID")
    payload = post(url.rstrip("/") + "/internal/partition/snapshot/create")
    if not isinstance(payload, list) or not payload:
        raise ValueError("snapshot API must return a nonempty list of paths")
    snapshots = []
    for raw in payload:
        path = validated_snapshot(raw, root)
        if not path.is_dir():
            raise ValueError("snapshot directory is unavailable on the mounted PVC")
        snapshots.append(
            {"path": str(path), "partition": path.relative_to(root.resolve()).parts[1]}
        )
    if len({entry["partition"] for entry in snapshots}) != len(snapshots):
        raise ValueError("snapshot API returned duplicate partitions")
    manifest = {"schema_version": 1, "kind": "logs", "run_id": run_id, "snapshots": snapshots}
    work.mkdir(parents=True, exist_ok=True)
    temporary = work / "manifest.json.tmp"
    temporary.write_text(json.dumps(manifest) + "\n")
    temporary.replace(work / "manifest.json")
    (work / "paths.tsv").write_text(
        "".join(f"{entry['path']}\t{entry['partition']}\n" for entry in snapshots)
    )


def cleanup_snapshots(url, root, work):
    manifest = json.loads((work / "manifest.json").read_text())
    if manifest.get("schema_version") != 1 or manifest.get("kind") != "logs":
        raise ValueError("unsupported snapshot manifest")
    snapshots = manifest.get("snapshots")
    if not isinstance(snapshots, list) or not snapshots:
        raise ValueError("empty snapshot manifest")
    paths = [validated_snapshot(entry["path"], root) for entry in snapshots]
    for path in paths:
        query = urlencode({"path": str(path)})
        post(url.rstrip("/") + "/internal/partition/snapshot/delete?" + query)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "cleanup"))
    action = parser.parse_args().action
    url = os.environ["SNAPSHOT_URL"]
    root = Path(os.environ.get("STORAGE_ROOT", "/storage"))
    work = Path(os.environ.get("WORK_DIR", "/work"))
    if action == "create":
        create_snapshots(url, root, work, os.environ["BACKUP_ID"])
    else:
        cleanup_snapshots(url, root, work)


if __name__ == "__main__":
    main()
