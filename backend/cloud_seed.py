"""One-command CLI to seed Neon Free Postgres with the local Deshpriya 6080 CRM database."""
from __future__ import annotations

import argparse
import json
import os
import sys

from backend.auth import seed_default_users
from backend.cloud_sync import (
    ensure_cloud_schema,
    push_db_snapshot_to_cloud,
    sync_blacklist_to_cloud,
    sync_campaign_to_cloud,
    sync_disposition_to_cloud,
    sync_user_to_cloud,
)
from backend.config import DB_PATH
from backend.database import db_session, init_db


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload local Deshpriya CRM database snapshot to Neon Postgres.")
    parser.add_argument("--url", help="PostgreSQL DATABASE_URL (or set DATABASE_URL env var)")
    args = parser.parse_args()

    if args.url:
        os.environ["DATABASE_URL"] = args.url.strip()

    if not os.environ.get("DATABASE_URL"):
        print("ERROR: Set DATABASE_URL environment variable or pass --url 'postgresql://...'", file=sys.stderr)
        sys.exit(1)

    if not DB_PATH.exists():
        print(f"ERROR: Local DB not found at {DB_PATH}. Run 'python -m backend.etl' first.", file=sys.stderr)
        sys.exit(1)

    init_db(DB_PATH)
    with db_session(DB_PATH) as conn:
        seed_default_users(conn)
        camps = [r["id"] for r in conn.execute("SELECT id FROM campaigns").fetchall()]
        users = [r["username"] for r in conn.execute("SELECT username FROM users").fetchall()]
        disps = [r["id"] for r in conn.execute("SELECT id FROM cre_outreach_log").fetchall()]
        bls = [r["phone_e164"] for r in conn.execute("SELECT phone_e164 FROM phone_blacklist").fetchall()]

    ensure_cloud_schema()
    snap_res = push_db_snapshot_to_cloud(DB_PATH)

    with db_session(DB_PATH) as conn:
        for c in camps:
            sync_campaign_to_cloud(conn, c)
        for u in users:
            sync_user_to_cloud(conn, u)
        for d in disps:
            sync_disposition_to_cloud(conn, d)
        for b in bls:
            sync_blacklist_to_cloud(conn, b)

    print(json.dumps({
        "status": "seeded_successfully",
        **snap_res,
        "campaigns_synced": len(camps),
        "users_synced": len(users),
        "dispositions_synced": len(disps),
        "blacklist_synced": len(bls),
    }, indent=2))


if __name__ == "__main__":
    main()
