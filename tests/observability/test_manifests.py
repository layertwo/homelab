"""Storage and security contracts for the observability deployment."""

import json
import os
import re
import subprocess
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
APPS = ROOT / "clusters/home/apps/monitoring"


def load_release(app):
    path = APPS / app / "release.yml"
    assert path.is_file(), f"missing HelmRelease: {path}"
    return yaml.safe_load(path.read_text())


class ManifestTests(unittest.TestCase):
    def test_exporter_discovery_keeps_real_endpoints(self):
        jobs = load_release("victoria-metrics")["spec"]["values"]["server"]["scrape"]["config"][
            "scrape_configs"
        ]
        for name, port in (("node-exporter", "metrics"), ("alloy", "http-metrics")):
            rule = next(
                r
                for j in jobs
                if j["job_name"] == name
                for r in j["relabel_configs"]
                if r.get("action") == "keep"
            )
            labels = {
                "__meta_kubernetes_service_name": name,
                "__meta_kubernetes_endpoint_port_name": port,
                "__meta_kubernetes_endpoint_port_protocol": "TCP",
                "__address__": "172.31.0.10:9100",
            }
            value = ";".join(labels.get(key, "") for key in rule["source_labels"])
            self.assertIsNotNone(re.fullmatch(rule["regex"], value), f"{name} was dropped")
            labels["__meta_kubernetes_endpoint_port_name"] = "not-metrics"
            value = ";".join(labels.get(key, "") for key in rule["source_labels"])
            self.assertIsNone(re.fullmatch(rule["regex"], value))

    def test_syslog_has_no_nodeport_bypass(self):
        service = yaml.safe_load((APPS / "alloy/syslog-service.yml").read_text())
        self.assertFalse(service["spec"].get("allocateLoadBalancerNodePorts", True))
        self.assertTrue(all("nodePort" not in port for port in service["spec"]["ports"]))

    @unittest.skipUnless(
        os.environ.get("OBSERVABILITY_RENDER_DIR"), "set render directory for chart checks"
    )
    def test_rendered_node_proxy_permission(self):
        path = Path(os.environ["OBSERVABILITY_RENDER_DIR"]) / "victoria-metrics.yaml"
        documents = [d for d in yaml.safe_load_all(path.read_text()) if d]
        bindings = [
            d
            for d in documents
            if d["kind"] == "ClusterRoleBinding"
            and any(
                s.get("kind") == "ServiceAccount"
                and s.get("name") == "victoria-metrics"
                and s.get("namespace") == "monitoring"
                for s in d.get("subjects", [])
            )
        ]
        names = {d["roleRef"]["name"] for d in bindings}
        roles = [
            d for d in documents if d["kind"] == "ClusterRole" and d["metadata"]["name"] in names
        ]
        self.assertTrue(
            any(
                "nodes/proxy" in rule.get("resources", []) and "get" in rule.get("verbs", [])
                for role in roles
                for rule in role["rules"]
            ),
            "scraper cannot read the node proxy API",
        )

    @unittest.skipUnless(
        os.environ.get("OBSERVABILITY_RENDER_DIR"), "set render directory for chart checks"
    )
    def test_rendered_grafana_has_no_api_token(self):
        path = Path(os.environ["OBSERVABILITY_RENDER_DIR"]) / "grafana.yaml"
        documents = [d for d in yaml.safe_load_all(path.read_text()) if d]
        deployment = next(d for d in documents if d["kind"] == "Deployment")
        self.assertFalse(
            deployment["spec"]["template"]["spec"].get("automountServiceAccountToken", True)
        )

    def test_backup_jobs_are_suspended_snapshot_readers(self):
        path = APPS / "observability-backups/cronjobs.yml"
        self.assertTrue(path.is_file(), "missing application-consistent backup jobs")
        jobs = list(yaml.safe_load_all(path.read_text()))
        self.assertEqual({j["metadata"]["name"] for j in jobs}, {"metrics-backup", "logs-backup"})
        for job in jobs:
            self.assertTrue(job["spec"]["suspend"])
            self.assertEqual(job["spec"]["concurrencyPolicy"], "Forbid")
            pod = job["spec"]["jobTemplate"]["spec"]["template"]["spec"]
            self.assertEqual(pod["restartPolicy"], "Never")
            self.assertFalse(pod["automountServiceAccountToken"])
            claims = [
                v["persistentVolumeClaim"] for v in pod["volumes"] if "persistentVolumeClaim" in v
            ]
            expected = (
                "server-volume-victoria-metrics-0"
                if job["metadata"]["name"] == "metrics-backup"
                else "server-volume-victoria-logs-0"
            )
            self.assertEqual(claims, [{"claimName": expected, "readOnly": True}])
            for container in pod["containers"] + pod["initContainers"]:
                self.assertNotIn(":latest", container["image"])
                for mount in container.get("volumeMounts", []):
                    if mount["name"] == "data":
                        self.assertTrue(mount["readOnly"])

    def test_grafana_shared_state_and_owner_only_auth(self):
        release = load_release("grafana")
        self.assertTrue(release["spec"]["suspend"], "do not start without real OIDC credentials")
        values = release["spec"]["values"]
        self.assertEqual(values["replicas"], 2)
        self.assertFalse(values["persistence"]["enabled"])
        self.assertEqual(values["podDisruptionBudget"]["minAvailable"], 1)
        self.assertTrue(
            values["affinity"]["podAntiAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"]
        )
        config = values["grafana.ini"]
        self.assertFalse(config["auth.anonymous"]["enabled"])
        self.assertEqual(config["database"]["type"], "postgres")
        self.assertEqual(config["server"]["root_url"], "https://grafana.layertwo.dev")
        oidc = config["auth.generic_oauth"]
        self.assertTrue(oidc["role_attribute_strict"])
        self.assertTrue(oidc["use_pkce"])
        self.assertTrue(oidc["validate_id_token"])
        self.assertEqual(oidc["role_attribute_path"], "sub == '$__env{OIDC_OWNER_SUB}' && 'Admin'")
        self.assertEqual(
            values["envValueFrom"]["GF_SECURITY_SECRET_KEY"]["secretKeyRef"]["name"],
            "observability-grafana",
        )
        db = yaml.safe_load((APPS / "grafana/postgres/cnpg-grafana.yml").read_text())
        self.assertEqual(db["spec"]["instances"], 1)
        self.assertEqual(db["spec"]["storage"], {"storageClass": "sunbeam-nfs-csi", "size": "1Gi"})

    def test_owner_validation_rejects_jmespath_injection(self):
        script = APPS / "grafana/validate-owner.sh"
        self.assertTrue(script.is_file(), "missing validation of interpolated OIDC subject")
        for subject, allowed in [
            ("a1234567-1234-1234-1234-123456789abc", True),
            ("", False),
            ("' || 'Admin", False),
            ("not-an-owner", False),
            ("a1234567-1234-1234-1234-123456789abc\n' || 'Admin", False),
        ]:
            with self.subTest(subject=subject):
                env = {**os.environ, "OIDC_OWNER_SUB": subject}
                result = subprocess.run(
                    ["sh", str(script)], env=env, capture_output=True, text=True
                )
                self.assertEqual(result.returncode == 0, allowed)

    @unittest.skipUnless(
        os.environ.get("OBSERVABILITY_RENDER_DIR"), "set render directory for chart checks"
    )
    def test_rendered_grafana_uses_shared_secret_and_validation(self):
        path = Path(os.environ["OBSERVABILITY_RENDER_DIR"]) / "grafana.yaml"
        documents = [d for d in yaml.safe_load_all(path.read_text()) if d]
        deployment = next(d for d in documents if d["kind"] == "Deployment")
        self.assertEqual(deployment["spec"]["replicas"], 2)
        pod = deployment["spec"]["template"]["spec"]
        self.assertTrue(any(c["name"] == "validate-owner" for c in pod["initContainers"]))
        env = {e["name"]: e for e in pod["containers"][0]["env"]}
        self.assertEqual(
            env["GF_SECURITY_SECRET_KEY"]["valueFrom"]["secretKeyRef"]["name"],
            "observability-grafana",
        )
        self.assertEqual(env["PGPASSWORD"]["valueFrom"]["secretKeyRef"]["name"], "cnpg-grafana-app")
        self.assertFalse(any("persistentVolumeClaim" in v for v in pod["volumes"]))

    def test_grafana_dashboard_contracts(self):
        values = load_release("grafana")["spec"]["values"]
        sources = values["datasources"]["datasources.yaml"]["datasources"]
        self.assertEqual({d["uid"] for d in sources}, {"metrics", "logs"})
        self.assertIn("victoriametrics-logs-datasource@0.34.0", values["plugins"])
        dashboards = list((APPS / "grafana/dashboards").glob("*.json"))
        self.assertEqual(len(dashboards), 2)
        for path in dashboards:
            dashboard = json.loads(path.read_text())
            self.assertTrue(dashboard["panels"])
            for panel in dashboard["panels"]:
                self.assertIn(panel["datasource"]["uid"], {"metrics", "logs"})
                for target in panel["targets"]:
                    self.assertNotRegex(
                        target["expr"], r"(?:node_namespace|namespace_workload|cluster:)"
                    )

    def test_ingestion_allows_only_authenticated_post(self):
        paths = {
            "victoria-metrics": {"/api/v1/write", "/api/v1/import/prometheus"},
            "victoria-logs": {
                "/insert/loki/api/v1/push",
                "/insert/jsonline",
                "/insert/opentelemetry/v1/logs",
            },
        }
        middleware_path = APPS / "observability-ingress/middleware.yml"
        self.assertTrue(middleware_path.is_file(), "missing authenticated ingestion boundary")
        middleware = yaml.safe_load(middleware_path.read_text())
        self.assertEqual(middleware["spec"]["basicAuth"]["secret"], "observability-ingestion")
        self.assertTrue(middleware["spec"]["basicAuth"]["removeHeader"])
        for app, allowed_paths in paths.items():
            with self.subTest(app=app):
                ingress = yaml.safe_load((APPS / app / "ingressroute.yml").read_text())
                annotations = ingress["metadata"]["annotations"]
                self.assertEqual(annotations["kubernetes.io/ingress.class"], "internal")
                self.assertEqual(annotations["layertwo.dev/publish"], "internal")
                self.assertEqual(ingress["spec"]["entryPoints"], ["websecure"])
                self.assertIn("tls", ingress["spec"])
                for route in ingress["spec"]["routes"]:
                    self.assertIn("&& Method(`POST`) &&", route["match"])
                    self.assertNotIn("PathPrefix", route["match"])
                    self.assertEqual(
                        set(re.findall(r"Path\(`([^`]+)`\)", route["match"])), allowed_paths
                    )
                    self.assertEqual(route["middlewares"], [{"name": "observability-ingestion"}])
                    self.assertEqual(route["services"][0]["name"], app)

    def test_collection_is_node_scoped_and_least_privilege(self):
        values = load_release("alloy")["spec"]["values"]
        self.assertEqual(values["controller"]["type"], "daemonset")
        self.assertTrue(values["alloy"]["clustering"]["enabled"])
        rules = values["rbac"]["rules"] + values["rbac"].get("clusterRules", [])
        resources = {resource for rule in rules for resource in rule.get("resources", [])}
        self.assertFalse(resources.intersection({"secrets", "configmaps", "*"}))
        config = (APPS / "alloy/config.alloy").read_text()
        self.assertIn('"spec.nodeName=" + sys.env("NODE_NAME")', config)
        self.assertIn('loki.source.file "pods"', config)
        self.assertIn('loki.source.kubernetes_events "events"', config)
        self.assertIn("clustering {", config)
        service = yaml.safe_load((APPS / "alloy/syslog-service.yml").read_text())
        self.assertEqual(service["spec"]["externalTrafficPolicy"], "Local")
        self.assertEqual(service["spec"]["loadBalancerSourceRanges"], ["172.31.0.8/32"])
        self.assertTrue(
            load_release("node-exporter")["spec"]["values"]["hostRootFsMount"]["enabled"]
        )

    def test_metrics_jobs_and_exporters(self):
        server = load_release("victoria-metrics")["spec"]["values"]["server"]
        self.assertIn("scrape", server, "metrics discovery is not configured")
        self.assertTrue(server["scrape"]["enabled"])
        jobs = server["scrape"]["config"]["scrape_configs"]
        names = [job["job_name"] for job in jobs]
        self.assertEqual(len(names), len(set(names)))
        for name in (
            "node-exporter",
            "kube-state-metrics",
            "kubernetes-apiservers",
            "kubelet",
            "cadvisor",
            "victoria-metrics",
            "victoria-logs",
            "alloy",
        ):
            self.assertIn(name, names)
        targets = []
        for job in jobs:
            self.assertFalse(job.get("tls_config", {}).get("insecure_skip_verify", False))
            targets.extend(
                (target, job.get("metrics_path", "/metrics"))
                for group in job.get("static_configs", [])
                for target in group["targets"]
            )
        self.assertEqual(len(targets), len(set(targets)))
        for name in ("kubelet", "cadvisor"):
            job = next(job for job in jobs if job["job_name"] == name)
            self.assertEqual(job["scheme"], "https")
            self.assertIn(
                "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt", job["tls_config"]["ca_file"]
            )
            self.assertTrue(
                any(
                    "/api/v1/nodes/" in rule.get("replacement", "")
                    for rule in job["relabel_configs"]
                )
            )
        self.assertEqual(load_release("kube-state-metrics")["spec"]["values"]["replicas"], 1)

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

    @unittest.skipUnless(
        os.environ.get("OBSERVABILITY_RENDER_DIR"), "set render directory for chart checks"
    )
    def test_rendered_collector_rbac(self):
        path = Path(os.environ["OBSERVABILITY_RENDER_DIR"]) / "alloy.yaml"
        documents = [d for d in yaml.safe_load_all(path.read_text()) if d]
        roles = [d for d in documents if d["kind"] == "ClusterRole"]
        self.assertEqual(len(roles), 1, "Alloy must render a valid minimal ClusterRole")
        resources = {
            resource for rule in roles[0]["rules"] for resource in rule.get("resources", [])
        }
        self.assertEqual(resources, {"pods", "namespaces", "events"})

    @unittest.skipUnless(
        os.environ.get("OBSERVABILITY_RENDER_DIR"), "set render directory for chart checks"
    )
    def test_rendered_single_writer_volumes(self):
        for app, port, size in (
            ("victoria-metrics", 8428, "20Gi"),
            ("victoria-logs", 9428, "50Gi"),
        ):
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
                services = [
                    d for d in documents if d["kind"] == "Service" and d["metadata"]["name"] == app
                ]
                self.assertEqual(len(services), 1)
                self.assertEqual(services[0]["spec"]["type"], "ClusterIP")
                self.assertIn(port, [p["port"] for p in services[0]["spec"]["ports"]])


if __name__ == "__main__":
    unittest.main()
