"""Static governance tests for canonical 5-file docs, deploy artifacts, CI, and showcase assets."""

import json
from pathlib import Path
import re

from PIL import Image
import yaml

from bybit_scanner.core import telemetry

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_canonical_root_and_docs_layout() -> None:
    root_md = list(REPO_ROOT.glob("*.md"))
    assert root_md == [], f"Unexpected root markdown files: {[p.name for p in root_md]}"

    root_files = {p.name for p in REPO_ROOT.iterdir() if p.is_file()}
    assert "LICENSE" in root_files

    docs_dir = REPO_ROOT / "docs"
    docs_md = {p.name for p in docs_dir.glob("*.md")}
    assert docs_md == {
        "README.md",
        "ARCHITECTURE.md",
        "DEPLOYMENT.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
    }

    deploy_md = list((REPO_ROOT / "deploy").rglob("*.md"))
    assert deploy_md == [], f"Unexpected markdown files under deploy/: {deploy_md}"


def test_docs_relative_links_and_placeholders() -> None:
    docs_dir = REPO_ROOT / "docs"
    md_link_re = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
    img_src_re = re.compile(r'<img[^>]+src="([^"]+)"')

    for md_file in sorted(docs_dir.glob("*.md")):
        content = md_file.read_text(encoding="utf-8")
        assert "youruser" not in content.lower()
        assert "your-username" not in content.lower()
        assert "CODE_OF_CONDUCT.md" not in content
        assert "backend/" not in content, f"Stale backend/ reference in {md_file.name}"
        assert "python cli.py" not in content, f"Stale root cli.py reference in {md_file.name}"
        assert "`cli.py`" not in content, f"Stale root cli.py reference in {md_file.name}"

        targets = md_link_re.findall(content) + img_src_re.findall(content)
        for raw_target in targets:
            target = raw_target.strip().split("#", 1)[0]
            if not target or target.startswith(("http://", "https://", "mailto:")):
                continue
            resolved = (md_file.parent / target).resolve()
            assert resolved.exists(), f"Broken relative link {raw_target!r} in {md_file.name}"


def test_dockerfile_and_compose_hardening() -> None:
    dockerfile_text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "USER appuser" in dockerfile_text
    assert "HEALTHCHECK" in dockerfile_text
    assert "bybit_scanner" in dockerfile_text

    compose_data = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose_data["services"]
    assert "bot" in services
    assert "prometheus" in services
    assert "grafana" in services

    assert "observability" in services["prometheus"]["profiles"]
    assert "observability" in services["grafana"]["profiles"]
    assert any("9090" in str(p) for p in services["prometheus"]["ports"])
    assert any("3001:3000" in str(p) for p in services["grafana"]["ports"])


def test_grafana_dashboard_references_all_scanner_metrics() -> None:
    dashboard_path = REPO_ROOT / "deploy" / "grafana" / "bybit-scanner-dashboard.json"
    dashboard_raw = dashboard_path.read_text(encoding="utf-8")
    dashboard_json = json.loads(dashboard_raw)
    assert isinstance(dashboard_json.get("panels"), list)

    expected_metrics = {
        family.name if not (family.type == "counter" and not family.name.endswith("_total")) else f"{family.name}_total"
        for family in telemetry.REGISTRY.collect()
    }
    assert len(expected_metrics) == 16
    for metric_name in expected_metrics:
        assert metric_name in dashboard_raw, f"Missing {metric_name} in Grafana dashboard"


def test_github_ci_minute_saving_config() -> None:
    ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    ci_data = yaml.safe_load(ci_path.read_text(encoding="utf-8"))

    triggers = ci_data.get("on", ci_data.get(True))
    assert isinstance(triggers, dict)
    assert "docs/**" in triggers["push"]["paths-ignore"]
    assert "docs/**" in triggers["pull_request"]["paths-ignore"]

    assert ci_data["concurrency"]["cancel-in-progress"] is True

    docker_job = ci_data["jobs"]["docker-ghcr"]
    condition = str(docker_job.get("if", ""))
    assert "refs/tags/v" in condition
    assert "workflow_dispatch" in condition


def test_showcase_assets_present_and_gif_valid() -> None:
    showcase_dir = REPO_ROOT / "assets" / "showcase"
    expected_pngs = [
        "01-live-scanner-signals.png",
        "02-zigzag-fibonacci-inspector.png",
        "03-non-repainting-backtest.png",
        "04-streams-telemetry-settings.png",
        "05-multi-exchange-execution.png",
    ]
    for filename in expected_pngs:
        png_path = showcase_dir / filename
        assert png_path.is_file(), f"Missing showcase image {filename}"
        assert png_path.stat().st_size > 0

    gif_path = showcase_dir / "scanner-showcase.gif"
    assert gif_path.is_file()
    assert gif_path.stat().st_size < 8 * 1024 * 1024
    with Image.open(gif_path) as gif_img:
        assert gif_img.format == "GIF"
        assert gif_img.is_animated
        duration_ms = 0
        for index in range(gif_img.n_frames):
            gif_img.seek(index)
            duration_ms += gif_img.info.get("duration", 0)
    assert duration_ms >= 6_000
