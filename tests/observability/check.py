"""Render the real charts, build Kustomizations, and run observability checks."""

import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
APPS = ROOT / "clusters/home/apps/monitoring"
RELEASES = (
    "victoria-metrics",
    "victoria-logs",
    "node-exporter",
    "kube-state-metrics",
    "alloy",
    "grafana",
)


def check(work):
    rendered = work / "rendered"
    rendered.mkdir(parents=True, exist_ok=True)

    def render(app):
        release = yaml.safe_load((APPS / app / "release.yml").read_text())
        chart = release["spec"]["chart"]["spec"]
        source = ROOT / "clusters/home/apps/charts/helm" / (chart["sourceRef"]["name"] + ".yml")
        repo = yaml.safe_load(source.read_text())["spec"]["url"]
        values = work / f"{app}-values.yml"
        values.write_text(yaml.safe_dump(release["spec"]["values"]))
        with (rendered / f"{app}.yaml").open("w") as output:
            subprocess.run(
                [
                    "helm",
                    "template",
                    app,
                    chart["chart"],
                    "--repo",
                    repo,
                    "--version",
                    chart["version"],
                    "--namespace",
                    "monitoring",
                    "--values",
                    str(values),
                ],
                stdout=output,
                check=True,
                cwd=ROOT,
            )
            output.write("\n---\n")
            output.flush()
            subprocess.run(["kubectl", "kustomize", str(APPS / app)], stdout=output, check=True)
        return app

    with ThreadPoolExecutor(max_workers=3) as pool:
        for app in pool.map(render, RELEASES):
            print(f"Rendered {app}", flush=True)
    for app in ("observability-ingress", "observability-backups"):
        subprocess.run(
            ["kubectl", "kustomize", str(APPS / app)], stdout=subprocess.DEVNULL, check=True
        )
    if os.environ.get("ALLOY_BINARY"):
        subprocess.run(
            [os.environ["ALLOY_BINARY"], "validate", str(APPS / "alloy/config.alloy")], check=True
        )
    if os.environ.get("VICTORIA_METRICS_BINARY"):
        values = yaml.safe_load((APPS / "victoria-metrics/release.yml").read_text())["spec"][
            "values"
        ]
        scrape = work / "scrape.yml"
        scrape.write_text(yaml.safe_dump(values["server"]["scrape"]["config"]))
        subprocess.run(
            [
                os.environ["VICTORIA_METRICS_BINARY"],
                f"-promscrape.config={scrape}",
                "-promscrape.config.dryRun",
            ],
            check=True,
        )
    env = {**os.environ, "OBSERVABILITY_RENDER_DIR": str(rendered)}
    subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests/observability", "-v"],
        env=env,
        cwd=ROOT,
        check=True,
    )


if __name__ == "__main__":
    directory = os.environ.get("OBSERVABILITY_CHECK_DIR")
    if directory:
        check(Path(directory).resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="observability-check-") as directory:
            check(Path(directory))
