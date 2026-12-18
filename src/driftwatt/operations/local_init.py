"""Create local-only least-privilege roles. Admin credentials stay in the launcher."""

import os

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from driftwatt.operations import db


def main() -> None:
    with psycopg.connect() as conn:
        for role, key in (("dw_writer", "DRIFTWATT_DSN"), ("dw_reader", "DW_READ_DSN")):
            if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
                password = conninfo_to_dict(os.environ[key])["password"]
                conn.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(password)
                    )
                )
        conn.execute("GRANT CREATE,USAGE ON SCHEMA public TO dw_writer")
    with db.connect() as writer:
        db.initialise(writer)
        writer.execute("GRANT SELECT ON dw_forecasts,dw_events TO dw_reader")


if __name__ == "__main__":
    main()
