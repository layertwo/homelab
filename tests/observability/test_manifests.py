"""Storage and security contracts for the observability deployment."""

import os
from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]
APPS = ROOT / "clusters/home/apps/monitoring"


def load_release(app):
    path = APPS / app / "release.yml"
    assert path.is_file(), f"missing HelmRelease: {path}"
    return yaml.safe_load(path.read_text())


class ManifestTests(unittest.TestCase):
    def test_single_writer_storage_and_retention(self):
        for app, size, retention in (
            ("victoria-metrics", "20Gi", "90d"),
            ("victoria-logs", "50Gi", "30d"),
        ):
            with self.subTest(app=app):
                server = load_release(app)["spec"]["values"]["server"]
                self.assertEqual(server["replicaCount"], 1)
                self.assertEqual(server["mode"], "statefulSet")
                self.assertEqual(server["persistentVolume"]["storageClassName"], "sunbeam-nfs-csi")
                self.assertEqual(server["persistentVolume"]["size"], size)
                self.assertEqual(server["retentionPeriod"], retention)
                self.assertEqual(server["service"]["type"], "ClusterIP")
                self.assertFalse(server["ingress"]["enabled"])
                self.assertNotIn("disableFsync", server["extraArgs"])
                self.assertFalse(server.get("nodeSelector"))
        self.assertFalse(load_release("victoria-logs")["spec"]["values"]["vector"]["enabled"])

    @unittest.skipUnless(os.environ.get("OBSERVABILITY_RENDER_DIR"), "set render directory for chart checks")
    def test_rendered_single_writer_volumes(self):
        for app, port, size in (("victoria-metrics", 8428, "20Gi"), ("victoria-logs", 9428, "50Gi")):
            with self.subTest(app=app):
                path = Path(os.environ["OBSERVABILITY_RENDER_DIR"]) / f"{app}.yaml"
                documents = [d for d in yaml.safe_load_all(path.read_text()) if d]
                stores = [d for d in documents if d["kind"] == "StatefulSet"]
                self.assertEqual(len(stores), 1)
                self.assertEqual(stores[0]["spec"]["replicas"], 1)
                claims = stores[0]["spec"]["volumeClaimTemplates"]
                self.assertEqual(len(claims), 1)
                self.assertEqual(claims[0]["spec"]["storageClassName"], "sunbeam-nfs-csi")
                self.assertEqual(claims[0]["spec"]["resources"]["requests"]["storage"], size)
                services = [d for d in documents if d["kind"] == "Service" and d["metadata"]["name"] == app]
                self.assertEqual(len(services), 1)
                self.assertEqual(services[0]["spec"]["type"], "ClusterIP")
                self.assertIn(port, [p["port"] for p in services[0]["spec"]["ports"]])


if __name__ == "__main__":
    unittest.main()
