"""Run the real backup shell against an isolated, filesystem-backed rclone double."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "clusters/home/apps/monitoring/observability-backups/backup.sh"
)

RCLONE = """#!/usr/bin/env python3
import os, pathlib, shutil, sys
command, *args = sys.argv[1:]
root = pathlib.Path(os.environ["REMOTE_ROOT"])
def path(value):
    return root / value.removeprefix("garage:")
if os.environ.get("FAIL_COMMAND") == command:
    sys.exit(19)
if command == "copy":
    shutil.copytree(args[0], path(args[1]), dirs_exist_ok=True)
elif command == "copyto":
    dest = path(args[1]); dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args[0], dest)
elif command == "rcat":
    dest = path(args[0]); dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(sys.stdin.buffer.read())
elif command == "lsf":
    for p in path(args[0]).iterdir():
        if p.is_dir(): print(p.name + "/")
elif command == "cat":
    try: sys.stdout.buffer.write(path(args[0]).read_bytes())
    except FileNotFoundError: sys.exit(1)
elif command == "purge":
    with (root / "purged.jsonl").open("a") as f:
        import json; f.write(json.dumps(args[0]) + "\\n")
    shutil.rmtree(path(args[0]))
else:
    raise SystemExit("unexpected rclone command: " + command)
"""


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(SCRIPT.is_file(), "missing backup upload/retention script")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.remote = self.root / "remote"
        self.work = self.root / "work"
        self.work.mkdir()
        self.source = self.root / "snapshot"
        self.source.mkdir()
        (self.source / "data").write_text("snapshot data")
        (self.work / "paths.tsv").write_text(f"{self.source}\t20261202\n")
        (self.work / "manifest.json").write_text(
            json.dumps(
                {
                    "run_id": "logs-backup-900",
                    "snapshots": [{"path": str(self.source), "partition": "20261202"}],
                }
            )
        )
        bindir = self.root / "bin"
        bindir.mkdir()
        executable = bindir / "rclone"
        executable.write_text(RCLONE)
        executable.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": str(bindir) + os.pathsep + os.environ["PATH"],
            "REMOTE_ROOT": str(self.remote),
            "WORK_DIR": str(self.work),
            "GARAGE_BUCKET": "bucket",
            "BACKUP_KIND": "logs",
            "BACKUP_ID": "logs-backup-900",
        }
        for number in range(100, 108):
            dest = self.remote / f"bucket/logs/logs-backup-{number}"
            dest.mkdir(parents=True)
            (dest / "_SUCCESS").write_text("complete\n")
        (self.remote / "bucket/logs/logs-backup-999").mkdir()
        (self.remote / "bucket/metrics/metrics-backup-1").mkdir(parents=True)

    def run_script(self, fail=""):
        return subprocess.run(
            ["sh", str(SCRIPT)],
            env={**self.env, "FAIL_COMMAND": fail},
            capture_output=True,
            text=True,
        )

    def test_retains_seven_complete_sets_without_deleting_incomplete_or_other_types(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        base = self.remote / "bucket/logs"
        completed = [p.name for p in base.iterdir() if (p / "_SUCCESS").exists()]
        self.assertEqual(
            set(completed), {f"logs-backup-{n}" for n in range(102, 108)} | {"logs-backup-900"}
        )
        self.assertTrue((base / "logs-backup-999").exists())
        self.assertTrue((self.remote / "bucket/metrics/metrics-backup-1").exists())
        self.assertEqual(
            (base / "logs-backup-900/partitions/20261202/data").read_text(), "snapshot data"
        )
        self.assertTrue((base / "logs-backup-900/manifest.json").exists())

    def test_upload_failure_never_marks_success_or_prunes(self):
        result = self.run_script("copy")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.remote / "bucket/logs/logs-backup-900/_SUCCESS").exists())
        self.assertFalse((self.remote / "purged.jsonl").exists())
        self.assertTrue((self.remote / "bucket/logs/logs-backup-100/_SUCCESS").exists())

    def test_marker_failure_never_prunes(self):
        result = self.run_script("rcat")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.remote / "purged.jsonl").exists())

    def test_retention_failure_is_visible(self):
        result = self.run_script("purge")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.remote / "bucket/logs/logs-backup-900/_SUCCESS").exists())

    def test_rejects_unsafe_or_mismatched_run_id_before_writing(self):
        for value in (
            "../metrics",
            "metrics-backup-900",
            "logs-backup-900/other",
            "logs-backup-900\nother",
        ):
            self.env["BACKUP_ID"] = value
            result = self.run_script()
            self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.remote / "purged.jsonl").exists())

    def test_rejects_multiline_bucket_before_writing(self):
        self.env["GARAGE_BUCKET"] = "bucket\nelsewhere"
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.remote / "purged.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
