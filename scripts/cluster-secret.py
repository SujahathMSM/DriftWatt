"""Create credentials once on the intended k3s context. Never write secrets to disk."""

import json
import secrets
import subprocess


def main() -> None:
    def dsn(role: str) -> str:
        return f"host=postgres user=dw_{role} password={secrets.token_hex(32)} dbname=postgres"

    data = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": "credentials", "namespace": "driftwatt"},
        "stringData": {
            "admin": secrets.token_hex(32),
            "grafana": secrets.token_hex(32),
            "reader": dsn("reader"),
            "writer": dsn("writer"),
        },
    }
    subprocess.run(
        ["kubectl", "create", "-f", "-"],
        input=json.dumps(data).encode(),
        check=True,
    )


if __name__ == "__main__":
    main()
