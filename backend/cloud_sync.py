"""Neon Free Postgres snapshot + live operational write replication for PC-independent Render Free hosting."""
from __future__ import annotations

import gzip
import hashlib
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Any

from backend.config import DB_PATH


def get_cloud_db_url() -> str | None:
    """Return normalized PostgreSQL connection string if DATABASE_URL is configured."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        return None
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if not url.startswith("postgresql://"):
        return None
    return url


def is_cloud_enabled() -> bool:
    return get_cloud_db_url() is not None


def _pg_connect():
    import psycopg  # Lazy import so local SQLite-only runs don't require psycopg
    url = get_cloud_db_url()
    if not url:
        raise RuntimeError("DATABASE_URL is not configured")
    return psycopg.connect(url, autocommit=True)


PG_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS crm_snapshots (
    id INTEGER PRIMARY KEY,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sha256 TEXT NOT NULL,
    db_gz BYTEA NOT NULL
);

CREATE TABLE IF NOT EXISTS cloud_users (
    username TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cloud_campaigns (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    daily_cap INTEGER NOT NULL DEFAULT 20,
    focus TEXT NOT NULL DEFAULT 'balanced',
    status TEXT NOT NULL DEFAULT 'active',
    offer_note TEXT,
    created_by TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cloud_dispositions (
    id INTEGER PRIMARY KEY,
    veh_key TEXT NOT NULL,
    chassis_no TEXT,
    campaign_id INTEGER,
    contact_phone TEXT,
    call_date TEXT NOT NULL,
    cre_name TEXT NOT NULL,
    bucket TEXT,
    outcome TEXT NOT NULL,
    competitor_name TEXT,
    actual_odometer_reported DOUBLE PRECISION,
    callback_date TEXT,
    notes TEXT,
    verified_conversion_jc_no TEXT,
    verified_conversion_dt TEXT,
    recovered_revenue_inr DOUBLE PRECISION DEFAULT 0.0,
    created_at TEXT NOT NULL
);
ALTER TABLE cloud_dispositions ADD COLUMN IF NOT EXISTS campaign_id INTEGER;
ALTER TABLE cloud_dispositions ADD COLUMN IF NOT EXISTS contact_phone TEXT;

CREATE TABLE IF NOT EXISTS cloud_blacklist (
    phone_e164 TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    reason TEXT,
    added_by TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cloud_entity_merges (
    cust_id_a TEXT NOT NULL,
    cust_id_b TEXT NOT NULL,
    status TEXT NOT NULL,
    resolved_at TEXT,
    PRIMARY KEY (cust_id_a, cust_id_b)
);

CREATE TABLE IF NOT EXISTS cloud_app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def ensure_cloud_schema() -> None:
    if not is_cloud_enabled():
        return
    with _pg_connect() as pg:
        with pg.cursor() as cur:
            cur.execute(PG_SCHEMA_SQL)


def push_db_snapshot_to_cloud(db_path: Path | str = DB_PATH) -> dict[str, Any]:
    """Safely checkpoint SQLite DB via backup(), gzip it, and store in Neon crm_snapshots."""
    if not is_cloud_enabled():
        return {"cloud_enabled": False}
    src_path = Path(db_path)
    if not src_path.exists():
        raise FileNotFoundError(f"Database not found: {src_path}")

    ensure_cloud_schema()
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    try:
        src_conn = sqlite3.connect(str(src_path), timeout=30.0)
        dst_conn = sqlite3.connect(str(tmp_path))
        src_conn.backup(dst_conn)
        dst_conn.close()
        src_conn.close()

        raw_bytes = tmp_path.read_bytes()
        gz_bytes = gzip.compress(raw_bytes, compresslevel=6)
        digest = hashlib.sha256(raw_bytes).hexdigest()

        with _pg_connect() as pg:
            with pg.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO crm_snapshots (id, updated_at, sha256, db_gz)
                    VALUES (1, NOW(), %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        updated_at = NOW(),
                        sha256 = EXCLUDED.sha256,
                        db_gz = EXCLUDED.db_gz
                    """,
                    (digest, gz_bytes),
                )
        return {
            "cloud_enabled": True,
            "raw_mb": round(len(raw_bytes) / (1024 * 1024), 2),
            "compressed_mb": round(len(gz_bytes) / (1024 * 1024), 2),
            "sha256": digest[:12],
        }
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def restore_from_cloud_on_startup(db_path: Path | str = DB_PATH) -> dict[str, Any]:
    """On cold Render container start, restore SQLite snapshot + replay live cloud operational tables."""
    if not is_cloud_enabled():
        return {"cloud_enabled": False, "restored": False}

    from backend.database import db_session, init_db
    from backend.etl import refresh_after_blacklist_change

    ensure_cloud_schema()
    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    restored_snapshot = False

    with _pg_connect() as pg:
        with pg.cursor() as cur:
            if not target.exists():
                cur.execute("SELECT db_gz FROM crm_snapshots WHERE id = 1")
                row = cur.fetchone()
                if row and row[0]:
                    raw_bytes = gzip.decompress(bytes(row[0]))
                    target.write_bytes(raw_bytes)
                    restored_snapshot = True

            init_db(target)

            # Replay live cloud campaigns, users, dispositions, blacklist, and entity merges
            cur.execute("SELECT id, name, start_date, end_date, daily_cap, focus, status, offer_note, created_by, created_at FROM cloud_campaigns")
            cloud_campaigns = cur.fetchall()

            cur.execute("SELECT username, display_name, role, password_hash, is_active, created_at FROM cloud_users")
            cloud_users = cur.fetchall()

            cur.execute(
                """
                SELECT id, veh_key, chassis_no, campaign_id, contact_phone, call_date, cre_name, bucket, outcome,
                       competitor_name, actual_odometer_reported, callback_date, notes,
                       verified_conversion_jc_no, verified_conversion_dt, recovered_revenue_inr, created_at
                FROM cloud_dispositions
                """
            )
            cloud_disps = cur.fetchall()

            cur.execute("SELECT phone_e164, status, reason, added_by, created_at FROM cloud_blacklist")
            cloud_bl = cur.fetchall()

            cur.execute("SELECT cust_id_a, cust_id_b, status, resolved_at FROM cloud_entity_merges")
            cloud_merges = cur.fetchall()

            cur.execute("SELECT key, value FROM cloud_app_settings")
            cloud_settings = cur.fetchall()

    with db_session(target) as conn:
        if cloud_campaigns:
            conn.executemany(
                """
                INSERT INTO campaigns(id, name, start_date, end_date, daily_cap, focus, status, offer_note, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    start_date = excluded.start_date,
                    end_date = excluded.end_date,
                    daily_cap = excluded.daily_cap,
                    focus = excluded.focus,
                    status = excluded.status,
                    offer_note = excluded.offer_note
                """,
                cloud_campaigns,
            )

        if cloud_users:
            conn.executemany(
                """
                INSERT INTO users(username, display_name, role, password_hash, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(username) DO UPDATE SET
                    display_name = excluded.display_name,
                    role = excluded.role,
                    password_hash = excluded.password_hash,
                    is_active = excluded.is_active
                """,
                cloud_users,
            )

        if cloud_disps:
            conn.executemany(
                """
                INSERT INTO cre_outreach_log (
                    id, veh_key, chassis_no, campaign_id, contact_phone, call_date, cre_name, bucket, outcome,
                    competitor_name, actual_odometer_reported, callback_date, notes,
                    verified_conversion_jc_no, verified_conversion_dt, recovered_revenue_inr, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    campaign_id = excluded.campaign_id,
                    contact_phone = excluded.contact_phone,
                    outcome = excluded.outcome,
                    notes = excluded.notes,
                    verified_conversion_jc_no = excluded.verified_conversion_jc_no,
                    verified_conversion_dt = excluded.verified_conversion_dt,
                    recovered_revenue_inr = excluded.recovered_revenue_inr
                """,
                cloud_disps,
            )
            # Re-apply latest disposition summary on vehicles_master
            seen_vks: set[str] = set()
            for d in conn.execute(
                "SELECT veh_key, call_date, outcome, callback_date FROM cre_outreach_log ORDER BY call_date DESC, id DESC"
            ).fetchall():
                if d["veh_key"] not in seen_vks:
                    seen_vks.add(d["veh_key"])
                    conn.execute(
                        "UPDATE vehicles_master SET last_call_date=?, last_disposition=?, last_callback_date=? WHERE veh_key=?",
                        (d["call_date"], d["outcome"], d["callback_date"], d["veh_key"]),
                    )

        if cloud_bl:
            conn.executemany(
                """
                INSERT INTO phone_blacklist(phone_e164, status, reason, added_by, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(phone_e164) DO UPDATE SET
                    status = excluded.status,
                    reason = excluded.reason,
                    added_by = excluded.added_by
                """,
                cloud_bl,
            )
            refresh_after_blacklist_change(conn)

        if cloud_merges:
            for ca, cb, st, res_at in cloud_merges:
                conn.execute(
                    "UPDATE entity_merge_candidates SET status=?, resolved_at=? WHERE cust_id_a=? AND cust_id_b=?",
                    (st, res_at, ca, cb),
                )

        if cloud_settings:
            conn.executemany(
                """
                INSERT INTO app_settings(key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                cloud_settings,
            )

    return {
        "cloud_enabled": True,
        "restored_snapshot": restored_snapshot,
        "replayed_campaigns": len(cloud_campaigns),
        "replayed_users": len(cloud_users),
        "replayed_dispositions": len(cloud_disps),
        "replayed_blacklist": len(cloud_bl),
    }


def sync_campaign_to_cloud(conn: sqlite3.Connection, campaign_id: int) -> None:
    if not is_cloud_enabled():
        return
    row = conn.execute(
        "SELECT id, name, start_date, end_date, daily_cap, focus, status, offer_note, created_by, created_at FROM campaigns WHERE id = ?",
        (campaign_id,),
    ).fetchone()
    if not row:
        return
    ensure_cloud_schema()
    with _pg_connect() as pg:
        with pg.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cloud_campaigns(id, name, start_date, end_date, daily_cap, focus, status, offer_note, created_by, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT(id) DO UPDATE SET
                    name = EXCLUDED.name,
                    start_date = EXCLUDED.start_date,
                    end_date = EXCLUDED.end_date,
                    daily_cap = EXCLUDED.daily_cap,
                    focus = EXCLUDED.focus,
                    status = EXCLUDED.status,
                    offer_note = EXCLUDED.offer_note
                """,
                tuple(row),
            )


def delete_campaign_from_cloud(campaign_id: int) -> None:
    if not is_cloud_enabled():
        return
    ensure_cloud_schema()
    with _pg_connect() as pg:
        with pg.cursor() as cur:
            cur.execute("DELETE FROM cloud_campaigns WHERE id = %s", (campaign_id,))


def sync_user_to_cloud(conn: sqlite3.Connection, username: str) -> None:
    if not is_cloud_enabled():
        return
    row = conn.execute(
        "SELECT username, display_name, role, password_hash, is_active, created_at FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    if not row:
        return
    ensure_cloud_schema()
    with _pg_connect() as pg:
        with pg.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cloud_users(username, display_name, role, password_hash, is_active, created_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT(username) DO UPDATE SET
                    display_name = EXCLUDED.display_name,
                    role = EXCLUDED.role,
                    password_hash = EXCLUDED.password_hash,
                    is_active = EXCLUDED.is_active
                """,
                tuple(row),
            )


def sync_disposition_to_cloud(conn: sqlite3.Connection, disp_id: int) -> None:
    if not is_cloud_enabled():
        return
    row = conn.execute(
        """
        SELECT id, veh_key, chassis_no, campaign_id, contact_phone, call_date, cre_name, bucket, outcome,
               competitor_name, actual_odometer_reported, callback_date, notes,
               verified_conversion_jc_no, verified_conversion_dt, recovered_revenue_inr, created_at
        FROM cre_outreach_log WHERE id = ?
        """,
        (disp_id,),
    ).fetchone()
    if not row:
        return
    ensure_cloud_schema()
    with _pg_connect() as pg:
        with pg.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cloud_dispositions (
                    id, veh_key, chassis_no, campaign_id, contact_phone, call_date, cre_name, bucket, outcome,
                    competitor_name, actual_odometer_reported, callback_date, notes,
                    verified_conversion_jc_no, verified_conversion_dt, recovered_revenue_inr, created_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT(id) DO UPDATE SET
                    campaign_id = EXCLUDED.campaign_id,
                    contact_phone = EXCLUDED.contact_phone,
                    outcome = EXCLUDED.outcome,
                    notes = EXCLUDED.notes,
                    verified_conversion_jc_no = EXCLUDED.verified_conversion_jc_no
                """,
                tuple(row),
            )


def sync_blacklist_to_cloud(conn: sqlite3.Connection, phone_e164: str) -> None:
    if not is_cloud_enabled():
        return
    row = conn.execute(
        "SELECT phone_e164, status, reason, added_by, created_at FROM phone_blacklist WHERE phone_e164 = ?",
        (phone_e164,),
    ).fetchone()
    if not row:
        return
    ensure_cloud_schema()
    with _pg_connect() as pg:
        with pg.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cloud_blacklist(phone_e164, status, reason, added_by, created_at)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT(phone_e164) DO UPDATE SET
                    status = EXCLUDED.status,
                    reason = EXCLUDED.reason,
                    added_by = EXCLUDED.added_by
                """,
                tuple(row),
            )


def delete_blacklist_from_cloud(phone_e164: str) -> None:
    if not is_cloud_enabled():
        return
    ensure_cloud_schema()
    with _pg_connect() as pg:
        with pg.cursor() as cur:
            cur.execute("DELETE FROM cloud_blacklist WHERE phone_e164 = %s", (phone_e164,))


def sync_entity_merge_to_cloud(conn: sqlite3.Connection, candidate_id: int) -> None:
    if not is_cloud_enabled():
        return
    row = conn.execute(
        "SELECT cust_id_a, cust_id_b, status, resolved_at FROM entity_merge_candidates WHERE id = ?",
        (candidate_id,),
    ).fetchone()
    if not row:
        return
    ensure_cloud_schema()
    with _pg_connect() as pg:
        with pg.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cloud_entity_merges(cust_id_a, cust_id_b, status, resolved_at)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT(cust_id_a, cust_id_b) DO UPDATE SET
                    status = EXCLUDED.status,
                    resolved_at = EXCLUDED.resolved_at
                """,
                tuple(row),
            )


def sync_app_setting_to_cloud(conn: sqlite3.Connection, key: str) -> None:
    if not is_cloud_enabled():
        return
    row = conn.execute("SELECT key, value FROM app_settings WHERE key = ?", (key,)).fetchone()
    if not row:
        return
    ensure_cloud_schema()
    with _pg_connect() as pg:
        with pg.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cloud_app_settings(key, value)
                VALUES (%s, %s)
                ON CONFLICT(key) DO UPDATE SET value = EXCLUDED.value
                """,
                tuple(row),
            )
