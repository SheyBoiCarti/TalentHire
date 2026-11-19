"""Host-only test verifying compose release boundaries and isolation."""

import json
import subprocess

import pytest

pytestmark = pytest.mark.host


def test_only_web_is_published_and_private_volumes_stay_private() -> None:
    config = json.loads(
        subprocess.check_output(
            ["docker", "compose", "config", "--format", "json"],
            text=True,
        )
    )
    assert "web" in config["services"], "web service must be defined"
    assert "api" in config["services"], "api service must be defined"
    assert "worker" in config["services"], "worker service must be defined"
    assert "db" in config["services"], "db service must be defined"

    for name, service in config["services"].items():
        ports = service.get("ports", [])
        if name == "web":
            assert len(ports) == 1, f"web service should have exactly 1 published port, got {ports}"
            assert ports[0]["host_ip"] == "127.0.0.1", f"web host_ip must be 127.0.0.1, got {ports[0]['host_ip']}"
            assert int(ports[0]["published"]) == 3000, f"web published port must be 3000, got {ports[0]['published']}"
            mounts = str(service.get("volumes", []))
            assert "documents" not in mounts and "secrets" not in mounts, (
                f"web service must never mount private volumes: {mounts}"
            )
        else:
            assert ports == [], f"service {name} must have no published ports, got {ports}"

        # Verify extra_hosts for api and worker so Linux host Ollama is reachable
        if name in ("api", "worker"):
            extra_hosts = str(service.get("extra_hosts", []))
            assert "host.docker.internal" in extra_hosts and "host-gateway" in extra_hosts, (
                f"service {name} must configure extra_hosts for host.docker.internal gateway, got {extra_hosts}"
            )
