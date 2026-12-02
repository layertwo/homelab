"""Snapshot manifests must never authorize reads or deletes outside the PVC."""

import importlib.util
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "clusters/home/apps/monitoring/observability-backups/snapshot.py"
)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(SCRIPT.is_file(), "missing snapshot manifest helper")
        spec = importlib.util.spec_from_file_location("snapshot", SCRIPT)
        self.snapshot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.snapshot)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "storage"
        self.work = Path(self.temp.name) / "work"
        self.work.mkdir()
        self.paths = [
            self.root / f"partitions/{day}/snapshots/20261202100000-ABC"
            for day in ("20261201", "20261202")
        ]
        for path in self.paths:
            path.mkdir(parents=True)
        self.payload = [str(path) for path in self.paths]
        self.http_status = 200
        self.requests = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                owner.requests.append(self.path)
                self.send_response(owner.http_status)
                self.end_headers()
                body = (
                    owner.payload
                    if urlsplit(self.path).path.endswith("/create")
                    else {"status": "ok"}
                )
                self.wfile.write(json.dumps(body).encode())

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"

    def test_manifest_contains_all_partitions_and_cleanup_only_deletes_those(self):
        self.snapshot.create_snapshots(self.url, self.root, self.work, "logs-backup-123")
        manifest = json.loads((self.work / "manifest.json").read_text())
        self.assertEqual([s["partition"] for s in manifest["snapshots"]], ["20261201", "20261202"])
        self.assertEqual(manifest["run_id"], "logs-backup-123")
        self.assertEqual(len((self.work / "paths.tsv").read_text().splitlines()), 2)
        self.snapshot.cleanup_snapshots(self.url, self.root, self.work)
        deletes = [
            parse_qs(urlsplit(request).query)["path"][0]
            for request in self.requests
            if "/delete?" in request
        ]
        self.assertEqual(deletes, self.payload)

    def test_rejects_traversal_live_partitions_newlines_and_symlinks(self):
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        link = self.root / "partitions/20261202/snapshots/link"
        link.symlink_to(outside, target_is_directory=True)
        for path in (
            "/etc/passwd",
            f"{self.root}/../outside",
            str(self.root / "partitions/20261201"),
            str(self.paths[0]) + "\nother",
            str(link),
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.snapshot.validated_snapshot(path, self.root)

    def test_bad_response_does_not_write_a_manifest(self):
        for payload in ({"error": "failure"}, [], ["/etc/passwd"]):
            self.payload = payload
            with self.assertRaises(ValueError):
                self.snapshot.create_snapshots(self.url, self.root, self.work, "logs-backup-123")
            self.assertFalse((self.work / "manifest.json").exists())

    def test_http_errors_are_not_reported_as_success(self):
        self.http_status = 503
        with self.assertRaises(HTTPError) as error:
            self.snapshot.create_snapshots(self.url, self.root, self.work, "logs-backup-123")
        error.exception.close()

    def test_cleanup_rejects_a_tampered_manifest(self):
        (self.work / "manifest.json").write_text(
            json.dumps({"snapshots": [{"path": "/etc/passwd", "partition": "20261201"}]})
        )
        with self.assertRaises(ValueError):
            self.snapshot.cleanup_snapshots(self.url, self.root, self.work)
        self.assertEqual(self.requests, [])

    def test_cleanup_http_failure_is_visible_and_manifest_is_preserved(self):
        self.snapshot.create_snapshots(self.url, self.root, self.work, "logs-backup-123")
        self.http_status = 503
        with self.assertRaises(HTTPError) as error:
            self.snapshot.cleanup_snapshots(self.url, self.root, self.work)
        error.exception.close()
        self.assertTrue((self.work / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
