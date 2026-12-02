"""Optional real-binary snapshot/restore checks; these do not test NFS or Garage."""

import importlib.util
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "clusters/home/apps/monitoring/observability-backups/snapshot.py"


@contextmanager
def running(binary, data):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(
            [
                binary,
                f"-storageDataPath={data}",
                f"-httpListenAddr=127.0.0.1:{port}",
                "-retentionPeriod=30d",
            ],
            stdout=log,
            stderr=log,
        )
        try:
            deadline = time.monotonic() + 15
            while True:
                try:
                    urlopen(url + "/health", timeout=1).close()
                    break
                except OSError:
                    if process.poll() is not None or time.monotonic() >= deadline:
                        log.seek(0)
                        raise AssertionError(log.read().decode())
                    time.sleep(0.05)
            yield url
        finally:
            process.terminate()
            process.wait(timeout=20)


class NativeTests(unittest.TestCase):
    @unittest.skipUnless(
        os.environ.get("VICTORIA_LOGS_BINARY"), "set VICTORIA_LOGS_BINARY for native restore test"
    )
    def test_victorialogs_snapshot_round_trip(self):
        spec = importlib.util.spec_from_file_location("snapshot", SCRIPT)
        snapshot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(snapshot)
        binary = os.environ["VICTORIA_LOGS_BINARY"]
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            data, work, restored = base / "data", base / "work", base / "restored"
            with running(binary, data) as url:
                request = Request(
                    url + "/insert/jsonline",
                    data=b'{"_msg":"backup-round-trip","source":"unittest"}\n',
                    headers={"Content-Type": "application/stream+json"},
                )
                urlopen(request, timeout=5).close()
                urlopen(Request(url + "/internal/force_flush", data=b""), timeout=5).close()
                snapshot.create_snapshots(url, data, work, "logs-backup-123")
                manifest = json.loads((work / "manifest.json").read_text())
                for entry in manifest["snapshots"]:
                    shutil.copytree(entry["path"], restored / "partitions" / entry["partition"])
                snapshot.cleanup_snapshots(url, data, work)
                self.assertTrue(
                    all(not Path(entry["path"]).exists() for entry in manifest["snapshots"])
                )
            with running(binary, restored) as url:
                request = Request(
                    url + "/select/logsql/query",
                    data=urlencode({"query": 'source:="unittest"'}).encode(),
                )
                result = urlopen(request, timeout=5).read().decode()
                self.assertIn("backup-round-trip", result)

    @unittest.skipUnless(
        all(
            os.environ.get(k)
            for k in ("VICTORIA_METRICS_BINARY", "VMBACKUP_BINARY", "VMRESTORE_BINARY")
        ),
        "set metric/backup/restore binary paths for native restore test",
    )
    def test_victoriametrics_snapshot_round_trip(self):
        binary = os.environ["VICTORIA_METRICS_BINARY"]
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            data, backup, restored = base / "data", base / "backup", base / "restored"
            with running(binary, data) as url:
                timestamp = int((time.time() - 60) * 1000)
                body = f'observability_backup_probe{{source="unittest"}} 7 {timestamp}\n'.encode()
                request = Request(url + "/api/v1/import/prometheus", data=body)
                urlopen(request, timeout=5).close()
                # Import is asynchronous; snapshot only after the source exposes the sample.
                deadline = time.monotonic() + 15
                while not urlopen(
                    url + "/api/v1/export?match[]=observability_backup_probe", timeout=5
                ).read():
                    self.assertLess(time.monotonic(), deadline, "sample never became readable")
                    time.sleep(0.05)
                subprocess.run(
                    [
                        os.environ["VMBACKUP_BINARY"],
                        f"-storageDataPath={data}",
                        f"-snapshot.createURL={url}/snapshot/create",
                        f"-dst=fs://{backup}",
                    ],
                    check=True,
                    capture_output=True,
                )
            subprocess.run(
                [
                    os.environ["VMRESTORE_BINARY"],
                    f"-storageDataPath={restored}",
                    f"-src=fs://{backup}",
                ],
                check=True,
                capture_output=True,
            )
            with running(binary, restored) as url:
                request = Request(
                    url + "/api/v1/query",
                    data=urlencode({"query": "observability_backup_probe"}).encode(),
                )
                result = json.loads(urlopen(request, timeout=5).read())
                self.assertEqual(result["data"]["result"][0]["value"][1], "7")


if __name__ == "__main__":
    unittest.main()
