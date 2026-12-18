"""Provision the same dashboard and alert rules in the bounded local trial."""

import hashlib
import hmac
from pathlib import Path

ROOT = Path(".runtime").resolve()
SOURCE = Path("deployment/k3s").resolve()


def settings(secret: str) -> dict[str, tuple[list[str], dict[str, str]]]:
    result: dict[str, tuple[list[str], dict[str, str]]] = {}
    prom = ROOT / "prometheus-3.17.0.windows-amd64/prometheus.exe"
    grafana = ROOT / "grafana/bin/grafana.exe"
    if prom.is_file():
        config = (SOURCE / "prometheus.yml").read_text()
        config = config.replace("api:8000", "127.0.0.1:18761").replace(
            "/etc/prometheus/rules.yml", '"' + (SOURCE / "rules.yml").as_posix() + '"'
        )
        path = ROOT / "prometheus.yml"
        path.write_text(config, encoding="utf8")
        result["prometheus"] = (
            [
                str(prom),
                "--web.listen-address=127.0.0.1:19090",
                f"--config.file={path}",
                f"--storage.tsdb.path={ROOT / 'metrics'}",
                "--storage.tsdb.retention.time=40d",
                "--storage.tsdb.retention.size=1GB",
            ],
            {},
        )
    if grafana.is_file() and "prometheus" in result:
        provisioning = ROOT / "provisioning"
        for name in ("datasources", "dashboards", "plugins", "alerting", "access-control"):
            (provisioning / name).mkdir(exist_ok=True, parents=True)
        (provisioning / "datasources/source.yaml").write_text(
            (SOURCE / "source.yaml").read_text().replace("prometheus:9090", "127.0.0.1:19090")
        )
        dashboards = ROOT / "dashboards"
        dashboards.mkdir(exist_ok=True)
        (dashboards / "dashboard.json").write_bytes((SOURCE / "dashboard.json").read_bytes())
        (provisioning / "dashboards/provider.yaml").write_text(
            (SOURCE / "provider.yaml").read_text().replace("/dashboards", dashboards.as_posix())
        )
        result["grafana"] = (
            [str(grafana), "server", "--homepath", str(ROOT / "grafana")],
            {
                "GF_PATHS_PROVISIONING": str(provisioning),
                "GF_SERVER_HTTP_ADDR": "127.0.0.1",
                "GF_SERVER_HTTP_PORT": "13000",
                "GF_SECURITY_ADMIN_PASSWORD": hmac.new(
                    secret.encode(), b"driftwatt-grafana", hashlib.sha256
                ).hexdigest(),
                "GF_ANALYTICS_REPORTING_ENABLED": "false",
                "GF_ANALYTICS_CHECK_FOR_UPDATES": "false",
                "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES": "false",
                "GF_PLUGINS_PREINSTALL_DISABLED": "true",
                "GF_USERS_ALLOW_SIGN_UP": "false",
                "GF_LOG_LEVEL": "warn",
            },
        )
    return result
