"""FastAPI application for Deshpriya Engineering (6080) CRM Web App."""
from __future__ import annotations

import csv
import gzip
import io
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.auth import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    create_session_token,
    get_session_secret,
    hash_password,
    require_admin,
    require_user,
    seed_default_users,
    verify_password,
)
from backend.cloud_sync import (
    delete_blacklist_from_cloud,
    delete_campaign_from_cloud,
    is_cloud_enabled,
    push_db_snapshot_to_cloud,
    restore_from_cloud_on_startup,
    sync_app_setting_to_cloud,
    sync_blacklist_to_cloud,
    sync_campaign_to_cloud,
    sync_disposition_to_cloud,
    sync_entity_merge_to_cloud,
    sync_user_to_cloud,
)
from backend.adaptive import (
    compute_adaptive_weights,
    enrich_with_campaign_status,
    get_cooldown_suppressed_vehicles,
    get_cre_audit_report,
    get_due_callbacks,
    normalize_cre_name,
    recalibrate_vehicle_on_odometer,
)
from backend.analytics import (
    get_best_roi_call_list,
    get_campaign_conversion_optimizer,
    get_consumables_forecast,
    get_pm_vehicles,
    get_predictable_next_fs,
    get_vecv_srm_dashboard,
)
from backend.config import BASE_DIR, DB_PATH, DEFAULT_CRES, SNAPSHOT_DATE, UPLOADS_DIR
from backend.database import db_session, init_db
from backend.etl import (
    ingest_single_source,
    rebuild_customers_and_vehicles,
    refresh_after_blacklist_change,
    run_full_etl,
)
from backend.hygiene import normalize_phone
from backend.schedules import get_oem_lubricant_quote
from backend.whatsapp import (
    OFFERS_SETTINGS_KEY,
    build_bulk_whatsapp_queue,
    detect_preferred_language,
    export_whatsapp_csv,
    generate_daily_authority_report,
    get_active_offers,
    get_ist_lock_status,
    get_ist_today,
    render_template,
    save_active_offers,
)

app = FastAPI(title="Deshpriya 6080 CRM", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class DispositionPayload(BaseModel):
    veh_key: str
    cre_name: str
    campaign_id: int | None = None
    contact_phone: str | None = None
    bucket: str | None = None
    outcome: str
    competitor_name: str | None = None
    actual_odometer_reported: float | None = None
    callback_date: str | None = None
    notes: str | None = None
    call_date: str | None = None


class CampaignCreatePayload(BaseModel):
    name: str
    start_date: str
    end_date: str
    daily_cap: int = 20
    focus: str = "balanced"
    offer_note: str | None = "Free Checkup + 5% off Parts & 10% off Labor on servicing"


class CampaignPatchPayload(BaseModel):
    name: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    daily_cap: int | None = None
    focus: str | None = None
    status: str | None = None  # 'active' | 'completed' | 'archived'
    offer_note: str | None = None


class BlacklistPayload(BaseModel):
    phone: str
    reason: str = "Workshop Staff / Invalid Contact"
    added_by: str = "Management"


class BlacklistActionPayload(BaseModel):
    status: str  # 'active' | 'dismissed'
    reason: str | None = None


class EntityMergePayload(BaseModel):
    candidate_id: int


class LoginPayload(BaseModel):
    username: str
    password: str


class ChangePasswordPayload(BaseModel):
    current_password: str
    new_password: str


class UserUpsertPayload(BaseModel):
    username: str
    display_name: str
    role: str = "cre"
    password: str | None = None


class UserPatchPayload(BaseModel):
    is_active: bool | None = None
    role: str | None = None
    display_name: str | None = None


class OfferSettingsPayload(BaseModel):
    offer_en: str
    offer_bn: str
    offer_hi: str
    validity_text: str = ""
    sender_name: str = "Sefali"
    campaign_id: int | None = None


class BulkLogItem(BaseModel):
    veh_key: str
    phone_e164: str
    bucket: str | None = None
    template_code: str = "T1"
    lang: str | None = None


class BulkLogPayload(BaseModel):
    items: list[BulkLogItem]
    campaign_id: int | None = None
    lang: str = "en"
    cre_name: str = "Sefali"


protected_router = APIRouter(dependencies=[Depends(require_user)])


@app.on_event("startup")
def _on_startup() -> None:
    if is_cloud_enabled():
        restore_from_cloud_on_startup(DB_PATH)
    init_db(DB_PATH)
    with db_session(DB_PATH) as conn:
        seed_default_users(conn)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "dealer_code": "6080", "cloud_sync": is_cloud_enabled(), "clock": get_ist_lock_status()}


@protected_router.get("/api/clock")
def live_clock() -> dict[str, Any]:
    return get_ist_lock_status()


@protected_router.get("/api/campaigns")
def list_campaigns() -> dict[str, Any]:
    today = get_ist_today()
    with db_session(DB_PATH) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM campaigns
                ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'completed' THEN 1 ELSE 2 END, id DESC
                """
            ).fetchall()
        ]
        for c in rows:
            cid = c["id"]
            st = conn.execute(
                """
                SELECT SUM(CASE WHEN outcome != 'WhatsApp Sent' THEN 1 ELSE 0 END) AS total_calls,
                       SUM(CASE WHEN outcome NOT IN ('WhatsApp Sent', 'Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS actual_connected_calls,
                       SUM(CASE WHEN outcome IN ('Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS unconnected_calls,
                       SUM(CASE WHEN outcome = 'WhatsApp Sent' THEN 1 ELSE 0 END) AS whatsapp_sent,
                       COUNT(DISTINCT CASE WHEN outcome != 'WhatsApp Sent' THEN COALESCE(contact_phone, veh_key) END) AS unique_contacts_called,
                       SUM(CASE WHEN outcome = 'Booked' THEN 1 ELSE 0 END) AS booked_count,
                       SUM(CASE WHEN outcome = 'Service Done - 6080' THEN 1 ELSE 0 END) AS service_done_6080,
                       SUM(CASE WHEN verified_conversion_jc_no IS NOT NULL THEN 1 ELSE 0 END) AS verified_conversions,
                       COALESCE(SUM(recovered_revenue_inr), 0) AS recovered_revenue_inr
                FROM cre_outreach_log
                WHERE campaign_id = ?
                """,
                (cid,),
            ).fetchone()
            c["total_calls"] = st["total_calls"] or 0
            c["actual_connected_calls"] = st["actual_connected_calls"] or 0
            c["unconnected_calls"] = st["unconnected_calls"] or 0
            c["whatsapp_sent"] = st["whatsapp_sent"] or 0
            c["unique_contacts_called"] = st["unique_contacts_called"] or 0
            c["booked_count"] = st["booked_count"] or 0
            c["service_done_6080"] = st["service_done_6080"] or 0
            c["verified_conversions"] = st["verified_conversions"] or 0
            c["recovered_revenue_inr"] = round(st["recovered_revenue_inr"] or 0.0, 2)
            c["callbacks_due"] = len(get_due_callbacks(conn, today, campaign_id=cid, limit=100))
    return {"items": rows, "today_ist": today}


@protected_router.post("/api/campaigns")
def create_campaign(payload: CampaignCreatePayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Campaign name is required")
    if payload.end_date < payload.start_date:
        raise HTTPException(status_code=400, detail="End date must be on or after start date")
    with db_session(DB_PATH) as conn:
        cur = conn.execute(
            """
            INSERT INTO campaigns(name, start_date, end_date, daily_cap, focus, status, offer_note, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, 'active', ?, ?, datetime('now'))
            """,
            (
                name,
                payload.start_date,
                payload.end_date,
                max(1, min(200, int(payload.daily_cap or 20))),
                payload.focus or "balanced",
                payload.offer_note,
                user["username"],
            ),
        )
        cid = int(cur.lastrowid)
        sync_campaign_to_cloud(conn, cid)
        row = dict(conn.execute("SELECT * FROM campaigns WHERE id = ?", (cid,)).fetchone())
    return {"status": "created", "campaign": row}


@protected_router.patch("/api/campaigns/{campaign_id}")
def patch_campaign(campaign_id: int, payload: CampaignPatchPayload) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Campaign not found")
        cur_data = dict(row)
        new_name = payload.name.strip() if payload.name else cur_data["name"]
        new_start = payload.start_date or cur_data["start_date"]
        new_end = payload.end_date or cur_data["end_date"]
        if new_end < new_start:
            raise HTTPException(status_code=400, detail="End date must be on or after start date")
        new_cap = max(1, min(200, int(payload.daily_cap))) if payload.daily_cap else cur_data["daily_cap"]
        new_focus = payload.focus or cur_data["focus"]
        new_status = payload.status if payload.status in ("active", "completed", "archived") else cur_data["status"]
        new_note = payload.offer_note if payload.offer_note is not None else cur_data["offer_note"]
        conn.execute(
            """
            UPDATE campaigns
            SET name=?, start_date=?, end_date=?, daily_cap=?, focus=?, status=?, offer_note=?
            WHERE id=?
            """,
            (new_name, new_start, new_end, new_cap, new_focus, new_status, new_note, campaign_id),
        )
        sync_campaign_to_cloud(conn, campaign_id)
        updated = dict(conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone())
    return {"status": "updated", "campaign": updated}


@app.delete("/api/campaigns/{campaign_id}")
def delete_campaign(campaign_id: int, _admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        total = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        if total <= 1:
            raise HTTPException(status_code=400, detail="Cannot delete the only remaining campaign")
        conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))
        delete_campaign_from_cloud(campaign_id)
    return {"status": "deleted", "id": campaign_id}


@app.post("/api/auth/login")
def login(payload: LoginPayload, request: Request) -> JSONResponse:
    uname = payload.username.strip().lower()
    with db_session(DB_PATH) as conn:
        seed_default_users(conn)
        row = conn.execute(
            "SELECT username, display_name, role, password_hash, is_active FROM users WHERE username = ?",
            (uname,),
        ).fetchone()
        if not row or row["is_active"] != 1 or not verify_password(payload.password, row["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid username or password")
        secret = get_session_secret(conn)
        token = create_session_token(row["username"], row["role"], row["display_name"], secret)
        user_obj = {
            "username": row["username"],
            "display_name": row["display_name"],
            "role": row["role"],
        }

    resp = JSONResponse({"user": user_obj, "token": token, "cloud_sync": is_cloud_enabled()})
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=is_https,
        max_age=SESSION_TTL_SECONDS,
        path="/",
    )
    return resp


@app.post("/api/auth/logout")
def logout() -> JSONResponse:
    resp = JSONResponse({"status": "logged_out"})
    resp.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return resp


@app.get("/api/auth/me")
def get_me(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return {"user": user, "cloud_sync": is_cloud_enabled()}


@app.post("/api/auth/change-password")
def change_password(payload: ChangePasswordPayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if len(payload.new_password) < 6:
        raise HTTPException(status_code=400, detail="New password must be at least 6 characters")
    with db_session(DB_PATH) as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE username = ?", (user["username"],)).fetchone()
        if not row or not verify_password(payload.current_password, row["password_hash"]):
            raise HTTPException(status_code=400, detail="Current password is incorrect")
        conn.execute("UPDATE users SET password_hash = ? WHERE username = ?", (hash_password(payload.new_password), user["username"]))
        sync_user_to_cloud(conn, user["username"])
    return {"status": "password_updated"}


@app.get("/api/auth/users")
def list_users(_admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT username, display_name, role, is_active, created_at FROM users ORDER BY role ASC, username ASC"
            ).fetchall()
        ]
    return {"items": rows, "cloud_sync": is_cloud_enabled()}


@app.post("/api/auth/users")
def upsert_user(payload: UserUpsertPayload, _admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    uname = payload.username.strip().lower()
    if not uname or len(uname) < 2:
        raise HTTPException(status_code=400, detail="Username must be at least 2 characters")
    if payload.role not in ("admin", "cre"):
        raise HTTPException(status_code=400, detail="Role must be 'admin' or 'cre'")
    with db_session(DB_PATH) as conn:
        existing = conn.execute("SELECT password_hash FROM users WHERE username = ?", (uname,)).fetchone()
        if existing:
            pw_hash = hash_password(payload.password) if (payload.password and len(payload.password) >= 6) else existing["password_hash"]
            conn.execute(
                "UPDATE users SET display_name = ?, role = ?, password_hash = ? WHERE username = ?",
                (payload.display_name.strip() or uname, payload.role, pw_hash, uname),
            )
        else:
            if not payload.password or len(payload.password) < 6:
                raise HTTPException(status_code=400, detail="Password (min 6 chars) required for new user")
            conn.execute(
                """
                INSERT INTO users(username, display_name, role, password_hash, is_active, created_at)
                VALUES (?, ?, ?, ?, 1, datetime('now'))
                """,
                (uname, payload.display_name.strip() or uname, payload.role, hash_password(payload.password)),
            )
        sync_user_to_cloud(conn, uname)
    return {"status": "saved", "username": uname}


@app.patch("/api/auth/users/{username}")
def patch_user(username: str, payload: UserPatchPayload, admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    uname = username.strip().lower()
    with db_session(DB_PATH) as conn:
        row = conn.execute("SELECT username, role, is_active FROM users WHERE username = ?", (uname,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="User not found")
        if uname == admin["username"] and payload.is_active is False:
            raise HTTPException(status_code=400, detail="Cannot deactivate your own active admin account")
        if payload.is_active is False and row["role"] == "admin":
            active_admins = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1").fetchone()[0]
            if active_admins <= 1:
                raise HTTPException(status_code=400, detail="Cannot deactivate the last active admin")
        if payload.is_active is not None:
            conn.execute("UPDATE users SET is_active = ? WHERE username = ?", (1 if payload.is_active else 0, uname))
        if payload.role in ("admin", "cre"):
            conn.execute("UPDATE users SET role = ? WHERE username = ?", (payload.role, uname))
        if payload.display_name:
            conn.execute("UPDATE users SET display_name = ? WHERE username = ?", (payload.display_name.strip(), uname))
        sync_user_to_cloud(conn, uname)
    return {"status": "updated", "username": uname}


@app.post("/api/cloud/sync-snapshot")
def manual_cloud_snapshot(_admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    if not is_cloud_enabled():
        return {"cloud_enabled": False, "message": "Running in local SQLite mode (DATABASE_URL not set)."}
    return push_db_snapshot_to_cloud(DB_PATH)


@app.get("/api/backup/export-json")
def export_backup_json(_admin: dict[str, Any] = Depends(require_admin)) -> Response:
    """Export portable JSON operational backup (campaigns, call logs, blacklist, users, merges, settings)."""
    today = get_ist_today()
    with db_session(DB_PATH) as conn:
        bundle = {
            "format_version": 2,
            "dealer_code": "6080",
            "exported_at_ist": get_ist_lock_status()["ist_time_full"],
            "campaigns": [dict(r) for r in conn.execute("SELECT * FROM campaigns ORDER BY id ASC").fetchall()],
            "cre_outreach_log": [dict(r) for r in conn.execute("SELECT * FROM cre_outreach_log ORDER BY id ASC").fetchall()],
            "phone_blacklist": [dict(r) for r in conn.execute("SELECT * FROM phone_blacklist").fetchall()],
            "users": [dict(r) for r in conn.execute("SELECT * FROM users").fetchall()],
            "entity_merge_candidates": [
                dict(r) for r in conn.execute("SELECT * FROM entity_merge_candidates WHERE status != 'pending'").fetchall()
            ],
            "app_settings": [dict(r) for r in conn.execute("SELECT * FROM app_settings").fetchall()],
        }
    return Response(
        content=json.dumps(bundle, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="deshpriya_6080_backup_{today}.json"'},
    )


@app.get("/api/backup/export-db")
def export_backup_db(_admin: dict[str, Any] = Depends(require_admin)) -> Response:
    """Safely checkpoint live SQLite DB via backup(), gzip, and download."""
    today = get_ist_today()
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        src = sqlite3.connect(str(DB_PATH), timeout=30.0)
        dst = sqlite3.connect(str(tmp_path))
        src.backup(dst)
        dst.close()
        src.close()
        gz_bytes = gzip.compress(tmp_path.read_bytes(), compresslevel=6)
    finally:
        tmp_path.unlink(missing_ok=True)
    return Response(
        content=gz_bytes,
        media_type="application/gzip",
        headers={"Content-Disposition": f'attachment; filename="deshpriya_6080_full_db_{today}.db.gz"'},
    )


@app.post("/api/backup/restore")
async def restore_backup(
    file: UploadFile = File(...),
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Restore from portable .json operational backup OR full .db.gz SQLite snapshot."""
    raw = await file.read()
    fname = (file.filename or "").lower()

    if fname.endswith(".json"):
        try:
            bundle = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON backup file: {exc}")
        if not isinstance(bundle, dict) or ("campaigns" not in bundle and "cre_outreach_log" not in bundle):
            raise HTTPException(status_code=400, detail="Unrecognized backup JSON structure")

        with db_session(DB_PATH) as conn:
            c_restored = 0
            for c in bundle.get("campaigns", []):
                conn.execute(
                    """
                    INSERT INTO campaigns(id, name, start_date, end_date, daily_cap, focus, status, offer_note, created_by, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        name=excluded.name, start_date=excluded.start_date, end_date=excluded.end_date,
                        daily_cap=excluded.daily_cap, focus=excluded.focus, status=excluded.status, offer_note=excluded.offer_note
                    """,
                    (
                        c["id"], c["name"], c["start_date"], c["end_date"],
                        c.get("daily_cap", 20), c.get("focus", "balanced"),
                        c.get("status", "active"), c.get("offer_note"),
                        c.get("created_by"), c.get("created_at") or "2026-12-18 00:00:00",
                    ),
                )
                sync_campaign_to_cloud(conn, int(c["id"]))
                c_restored += 1

            d_restored = 0
            for d in bundle.get("cre_outreach_log", []):
                conn.execute(
                    """
                    INSERT INTO cre_outreach_log (
                        id, veh_key, chassis_no, campaign_id, contact_phone, call_date, cre_name, bucket, outcome,
                        competitor_name, actual_odometer_reported, callback_date, notes,
                        verified_conversion_jc_no, verified_conversion_dt, recovered_revenue_inr, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        campaign_id=excluded.campaign_id, contact_phone=excluded.contact_phone,
                        outcome=excluded.outcome, notes=excluded.notes, callback_date=excluded.callback_date,
                        verified_conversion_jc_no=excluded.verified_conversion_jc_no,
                        verified_conversion_dt=excluded.verified_conversion_dt,
                        recovered_revenue_inr=excluded.recovered_revenue_inr
                    """,
                    (
                        d["id"], d["veh_key"], d.get("chassis_no"), d.get("campaign_id"), d.get("contact_phone"),
                        d["call_date"], d["cre_name"], d.get("bucket"), d["outcome"],
                        d.get("competitor_name"), d.get("actual_odometer_reported"), d.get("callback_date"),
                        d.get("notes"), d.get("verified_conversion_jc_no"), d.get("verified_conversion_dt"),
                        d.get("recovered_revenue_inr", 0.0), d.get("created_at") or "2026-12-18 00:00:00",
                    ),
                )
                sync_disposition_to_cloud(conn, int(d["id"]))
                d_restored += 1

            bl_restored = 0
            for b in bundle.get("phone_blacklist", []):
                conn.execute(
                    """
                    INSERT INTO phone_blacklist(phone_e164, status, reason, added_by, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(phone_e164) DO UPDATE SET
                        status=excluded.status, reason=excluded.reason, added_by=excluded.added_by
                    """,
                    (b["phone_e164"], b["status"], b.get("reason"), b.get("added_by"), b.get("created_at") or "2026-12-18 00:00:00"),
                )
                sync_blacklist_to_cloud(conn, b["phone_e164"])
                bl_restored += 1

            u_restored = 0
            for u in bundle.get("users", []):
                conn.execute(
                    """
                    INSERT INTO users(username, display_name, role, password_hash, is_active, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(username) DO UPDATE SET
                        display_name=excluded.display_name, role=excluded.role,
                        password_hash=excluded.password_hash, is_active=excluded.is_active
                    """,
                    (u["username"], u["display_name"], u["role"], u["password_hash"], u.get("is_active", 1), u.get("created_at") or "2026-12-18 00:00:00"),
                )
                sync_user_to_cloud(conn, u["username"])
                u_restored += 1

            for st in bundle.get("app_settings", []):
                if st.get("key") and st.get("value") is not None:
                    conn.execute(
                        """
                        INSERT INTO app_settings(key, value) VALUES (?, ?)
                        ON CONFLICT(key) DO UPDATE SET value = excluded.value
                        """,
                        (st["key"], st["value"]),
                    )
                    if st["key"] == OFFERS_SETTINGS_KEY:
                        sync_app_setting_to_cloud(conn, st["key"])

            refresh_after_blacklist_change(conn)
            # Re-apply latest dispositions onto vehicles_master
            seen_vks: set[str] = set()
            for r in conn.execute("SELECT veh_key, call_date, outcome, callback_date FROM cre_outreach_log ORDER BY call_date DESC, id DESC").fetchall():
                if r["veh_key"] not in seen_vks:
                    seen_vks.add(r["veh_key"])
                    conn.execute(
                        "UPDATE vehicles_master SET last_call_date=?, last_disposition=?, last_callback_date=? WHERE veh_key=?",
                        (r["call_date"], r["outcome"], r["callback_date"], r["veh_key"]),
                    )
        return {
            "status": "restored_json",
            "campaigns": c_restored,
            "dispositions": d_restored,
            "blacklist": bl_restored,
            "users": u_restored,
        }

    elif fname.endswith(".db.gz") or fname.endswith(".gz") or fname.endswith(".db"):
        db_bytes = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
        if not db_bytes.startswith(b"SQLite format 3\x00"):
            raise HTTPException(status_code=400, detail="Uploaded file is not a valid SQLite database")
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            tmp_path.write_bytes(db_bytes)
        try:
            chk = sqlite3.connect(str(tmp_path))
            tbl = chk.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='vehicles_master'").fetchone()
            chk.close()
            if not tbl:
                raise HTTPException(status_code=400, detail="Database is missing vehicles_master table")
            # Remove stale WAL/SHM before replacing
            for suffix in ("-wal", "-shm"):
                p = Path(str(DB_PATH) + suffix)
                if p.exists():
                    p.unlink(missing_ok=True)
            shutil.copy2(tmp_path, DB_PATH)
        finally:
            tmp_path.unlink(missing_ok=True)
        init_db(DB_PATH)
        cloud_res = push_db_snapshot_to_cloud(DB_PATH) if is_cloud_enabled() else {"cloud_enabled": False}
        return {"status": "restored_db", "size_mb": round(len(db_bytes) / (1024 * 1024), 2), "cloud": cloud_res}
    else:
        raise HTTPException(status_code=400, detail="Upload a .json or .db.gz backup file")


@protected_router.get("/api/dashboard/summary")
def dashboard_summary(
    campaign_id: int | None = Query(None),
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    today = get_ist_today()
    with db_session(DB_PATH) as conn:
        counts = conn.execute(
            """
            SELECT
                COUNT(*) AS total_master,
                SUM(CASE WHEN is_6080_vehicle=1 AND is_vecv_oem=0 THEN 1 ELSE 0 END) AS retail_6080_vehicles,
                SUM(CASE WHEN is_6080_vehicle=1 AND is_vecv_oem=1 THEN 1 ELSE 0 END) AS vecv_oem_vehicles,
                SUM(CASE WHEN is_b2b_quarantined=1 THEN 1 ELSE 0 END) AS b2b_quarantined,
                SUM(CASE WHEN priority_bucket='P1' AND is_vecv_oem=0 AND is_b2b_quarantined=0 THEN 1 ELSE 0 END) AS p1_count,
                SUM(CASE WHEN priority_bucket='P2' AND is_vecv_oem=0 AND is_b2b_quarantined=0 THEN 1 ELSE 0 END) AS p2_count,
                SUM(CASE WHEN priority_bucket='P3' AND is_vecv_oem=0 AND is_b2b_quarantined=0 THEN 1 ELSE 0 END) AS p3_count,
                SUM(CASE WHEN priority_bucket='P4' AND is_vecv_oem=0 AND is_b2b_quarantined=0 THEN 1 ELSE 0 END) AS p4_count,
                SUM(CASE WHEN priority_bucket='P5' AND is_vecv_oem=0 AND is_b2b_quarantined=0 THEN 1 ELSE 0 END) AS p5_count,
                SUM(CASE WHEN is_active_ghost=1 AND is_vecv_oem=0 AND is_b2b_quarantined=0 THEN 1 ELSE 0 END) AS active_ghosts,
                SUM(CASE WHEN is_6081_defector=1 AND is_vecv_oem=0 AND is_b2b_quarantined=0 THEN 1 ELSE 0 END) AS defectors_6081,
                SUM(CASE WHEN is_parts_only_leakage=1 AND is_vecv_oem=0 AND is_b2b_quarantined=0 THEN 1 ELSE 0 END) AS parts_leakage_vehs,
                SUM(CASE WHEN major_overhaul_due=1 AND is_vecv_oem=0 AND is_b2b_quarantined=0 THEN 1 ELSE 0 END) AS major_overhaul_due,
                SUM(CASE WHEN is_unbilled_walkaway_2026=1 AND is_vecv_oem=0 THEN 1 ELSE 0 END) AS walkaways_2026,
                SUM(CASE WHEN next_fs_stage IS NOT NULL AND is_vecv_oem=0 AND is_b2b_quarantined=0 THEN 1 ELSE 0 END) AS fs_pipeline,
                COALESCE(SUM(CASE WHEN priority_bucket IN ('P1','P2','P3','P4') AND is_vecv_oem=0 AND is_b2b_quarantined=0 THEN est_ticket_inr ELSE 0 END), 0) AS pipeline_est_inr
            FROM vehicles_master
            """
        ).fetchone()

        rev_row = conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN plant='6080' AND stream='05' THEN grand_total ELSE 0 END), 0) AS service_6080_inr,
                COALESCE(SUM(CASE WHEN plant='6080' AND stream='04' THEN grand_total ELSE 0 END), 0) AS otc_6080_inr,
                COALESCE(SUM(CASE WHEN plant='6081' AND is_retail=1 THEN grand_total ELSE 0 END), 0) AS competitor_6081_inr
            FROM ageing_invoices
            """
        ).fetchone()

        item_row = conn.execute(
            """
            SELECT COUNT(*) AS item_lines_count,
                   COALESCE(SUM(CASE WHEN is_valid_revenue=1 THEN net_val_wo_tax + total_tax ELSE 0 END), 0) AS item_rev_inr
            FROM item_lines
            """
        ).fetchone()

        camp_daily_cap = 20
        if campaign_id is not None:
            crow_cap = conn.execute("SELECT daily_cap FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
            if crow_cap and crow_cap["daily_cap"]:
                camp_daily_cap = int(crow_cap["daily_cap"])
            outreach_row = conn.execute(
                """
                SELECT SUM(CASE WHEN outcome != 'WhatsApp Sent' THEN 1 ELSE 0 END) AS total_calls,
                       SUM(CASE WHEN outcome NOT IN ('WhatsApp Sent', 'Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS actual_connected_calls,
                       SUM(CASE WHEN outcome IN ('Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS unconnected_calls,
                       SUM(CASE WHEN outcome = 'WhatsApp Sent' THEN 1 ELSE 0 END) AS whatsapp_sent,
                       SUM(CASE WHEN outcome='Booked' THEN 1 ELSE 0 END) AS total_booked,
                       SUM(CASE WHEN outcome='Service Done - 6080' THEN 1 ELSE 0 END) AS service_done_6080,
                       SUM(CASE WHEN call_date = ? AND outcome != 'WhatsApp Sent' THEN 1 ELSE 0 END) AS today_attempted,
                       SUM(CASE WHEN call_date = ? AND outcome NOT IN ('WhatsApp Sent', 'Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS today_connected,
                       SUM(CASE WHEN call_date = ? AND outcome IN ('Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS today_unconnected,
                       SUM(CASE WHEN call_date = ? AND outcome = 'WhatsApp Sent' THEN 1 ELSE 0 END) AS today_whatsapp,
                       SUM(CASE WHEN call_date = ? AND outcome = 'Booked' THEN 1 ELSE 0 END) AS today_booked,
                       SUM(CASE WHEN call_date = ? AND outcome = 'Service Done - 6080' THEN 1 ELSE 0 END) AS today_service_done_6080,
                       SUM(CASE WHEN verified_conversion_jc_no IS NOT NULL THEN 1 ELSE 0 END) AS verified_conversions,
                       COALESCE(SUM(recovered_revenue_inr), 0) AS recovered_revenue_inr
                FROM cre_outreach_log
                WHERE campaign_id = ?
                """,
                (today, today, today, today, today, today, campaign_id),
            ).fetchone()
        else:
            outreach_row = conn.execute(
                """
                SELECT SUM(CASE WHEN outcome != 'WhatsApp Sent' THEN 1 ELSE 0 END) AS total_calls,
                       SUM(CASE WHEN outcome NOT IN ('WhatsApp Sent', 'Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS actual_connected_calls,
                       SUM(CASE WHEN outcome IN ('Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS unconnected_calls,
                       SUM(CASE WHEN outcome = 'WhatsApp Sent' THEN 1 ELSE 0 END) AS whatsapp_sent,
                       SUM(CASE WHEN outcome='Booked' THEN 1 ELSE 0 END) AS total_booked,
                       SUM(CASE WHEN outcome='Service Done - 6080' THEN 1 ELSE 0 END) AS service_done_6080,
                       SUM(CASE WHEN call_date = ? AND outcome != 'WhatsApp Sent' THEN 1 ELSE 0 END) AS today_attempted,
                       SUM(CASE WHEN call_date = ? AND outcome NOT IN ('WhatsApp Sent', 'Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS today_connected,
                       SUM(CASE WHEN call_date = ? AND outcome IN ('Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS today_unconnected,
                       SUM(CASE WHEN call_date = ? AND outcome = 'WhatsApp Sent' THEN 1 ELSE 0 END) AS today_whatsapp,
                       SUM(CASE WHEN call_date = ? AND outcome = 'Booked' THEN 1 ELSE 0 END) AS today_booked,
                       SUM(CASE WHEN call_date = ? AND outcome = 'Service Done - 6080' THEN 1 ELSE 0 END) AS today_service_done_6080,
                       SUM(CASE WHEN verified_conversion_jc_no IS NOT NULL THEN 1 ELSE 0 END) AS verified_conversions,
                       COALESCE(SUM(recovered_revenue_inr), 0) AS recovered_revenue_inr
                FROM cre_outreach_log
                """,
                (today, today, today, today, today, today),
            ).fetchone()
        outreach_dict = {k: (v or 0) for k, v in (dict(outreach_row) if outreach_row else {}).items()}
        outreach_dict["daily_target"] = camp_daily_cap

        my_cre_name = normalize_cre_name(user.get("display_name") or user.get("username"))
        my_cre_key = my_cre_name.lower()
        my_params: list[Any] = [today]
        my_where = "WHERE call_date = ?"
        if campaign_id is not None:
            my_where += " AND campaign_id = ?"
            my_params.append(campaign_id)
        my_today = {
            "cre_name": my_cre_name,
            "attempted": 0,
            "connected": 0,
            "unconnected": 0,
            "booked": 0,
            "service_done_6080": 0,
            "whatsapp_sent": 0,
            "daily_target": camp_daily_cap,
        }
        for mr in conn.execute(f"SELECT cre_name, outcome FROM cre_outreach_log {my_where}", my_params).fetchall():
            if normalize_cre_name(mr["cre_name"]).lower() != my_cre_key:
                continue
            mo = mr["outcome"] or ""
            if mo == "WhatsApp Sent":
                my_today["whatsapp_sent"] += 1
            else:
                my_today["attempted"] += 1
                if mo in ("Not Reachable", "Wrong Number"):
                    my_today["unconnected"] += 1
                else:
                    my_today["connected"] += 1
                if mo == "Booked":
                    my_today["booked"] += 1
                elif mo == "Service Done - 6080":
                    my_today["service_done_6080"] += 1

        bl_pending = conn.execute("SELECT COUNT(*) FROM phone_blacklist WHERE status='suggested'").fetchone()[0]
        bl_active = conn.execute("SELECT COUNT(*) FROM phone_blacklist WHERE status='active'").fetchone()[0]
        due_callbacks = get_due_callbacks(conn, today, campaign_id=campaign_id, limit=15)
        adaptive = compute_adaptive_weights(conn, campaign_id=campaign_id)
        ingests = [
            dict(r)
            for r in conn.execute("SELECT source_name, rows_upserted, delta_rows, run_at, duration_sec FROM ingest_runs ORDER BY id DESC LIMIT 6").fetchall()
        ]
        if campaign_id is not None:
            recent_convs = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT o.*, v.customer_name, v.reg_no, v.model
                    FROM cre_outreach_log o
                    LEFT JOIN vehicles_master v ON o.veh_key = v.veh_key
                    WHERE o.campaign_id = ?
                    ORDER BY o.id DESC LIMIT 8
                    """,
                    (campaign_id,),
                ).fetchall()
            ]
        else:
            recent_convs = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT o.*, v.customer_name, v.reg_no, v.model
                    FROM cre_outreach_log o
                    LEFT JOIN vehicles_master v ON o.veh_key = v.veh_key
                    ORDER BY o.id DESC LIMIT 8
                    """
                ).fetchall()
            ]

    return {
        "snapshot_date": SNAPSHOT_DATE,
        "today_ist": today,
        "campaign_id": campaign_id,
        "ist_lock": get_ist_lock_status(),
        "cres": DEFAULT_CRES,
        "kpis": dict(counts) if counts else {},
        "revenue": dict(rev_row) if rev_row else {},
        "item_report": dict(item_row) if item_row else {},
        "outreach": outreach_dict,
        "my_today": my_today,
        "blacklist": {"active": bl_active, "suggested_pending": bl_pending},
        "due_callbacks": due_callbacks,
        "adaptive": adaptive,
        "recent_ingests": ingests,
        "recent_outreach": recent_convs,
    }


@protected_router.get("/api/queues/{bucket}")
def list_queue(
    bucket: str,
    cre_cap: bool = Query(False, description="Apply daily CRE cap of 20 highest-ROI reachable vehicles"),
    cap_limit: int = Query(20, ge=5, le=100),
    segment: str = Query("ALL"),
    fuel: str = Query("ALL"),
    search: str = Query(""),
    parts_intercept_only: bool = Query(False),
    limit: int = Query(200, ge=1, le=1000),
    campaign_id: int | None = Query(None),
) -> dict[str, Any]:
    b = bucket.upper()
    where = ["is_vecv_oem = 0", "is_b2b_quarantined = 0"]
    params: list[Any] = []
    if b != "ALL":
        where.append("priority_bucket = ?")
        params.append(b)
    else:
        where.append("priority_bucket IS NOT NULL")

    if segment.upper() != "ALL":
        where.append("segment = ?")
        params.append(segment.upper())
    if fuel.upper() != "ALL":
        where.append("fuel_type = ?")
        params.append(fuel.upper())
    if parts_intercept_only:
        where.append("is_parts_only_leakage = 1")
    if cre_cap:
        where.append("(owner_phone IS NOT NULL OR driver_phone IS NOT NULL)")
        if campaign_id is not None:
            where.append(
                "(last_disposition IS NULL OR last_disposition != 'Vehicle Sold')"
            )
            where.append(
                "veh_key NOT IN (SELECT veh_key FROM cre_outreach_log WHERE campaign_id = ? AND outcome IN ('Booked', 'Service Done - 6080'))"
            )
            params.append(campaign_id)
        else:
            where.append("(last_disposition IS NULL OR last_disposition NOT IN ('Booked', 'Service Done - 6080', 'Vehicle Sold'))")
    if search.strip():
        like = f"%{search.strip()}%"
        where.append("(chassis_no LIKE ? OR reg_no LIKE ? OR customer_name LIKE ? OR owner_phone LIKE ? OR driver_phone LIKE ?)")
        params.extend([like, like, like, like, like])

    eff_limit = cap_limit if cre_cap else limit
    sql = f"""
        SELECT * FROM vehicles_master
        WHERE {' AND '.join(where)}
        ORDER BY priority_rank_score DESC, revenue_at_risk_score DESC
        LIMIT ?
    """
    with db_session(DB_PATH) as conn:
        rows = [dict(r) for r in conn.execute(sql, [*params, eff_limit]).fetchall()]
        total = conn.execute(f"SELECT COUNT(*) FROM vehicles_master WHERE {' AND '.join(where)}", params).fetchone()[0]
        enrich_with_campaign_status(conn, rows, campaign_id=campaign_id)
    return {"bucket": b, "cre_cap": cre_cap, "campaign_id": campaign_id, "total_matching": total, "count": len(rows), "items": rows}


@protected_router.get("/api/vehicles/search")
def global_vehicle_search(q: str = Query(..., min_length=2), limit: int = Query(15, ge=1, le=50)) -> dict[str, Any]:
    like = f"%{q.strip()}%"
    with db_session(DB_PATH) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT veh_key, chassis_no, reg_no, customer_name, model, priority_bucket, owner_phone, driver_phone, is_vecv_oem, is_b2b_quarantined
                FROM vehicles_master
                WHERE chassis_no LIKE ? OR reg_no LIKE ? OR customer_name LIKE ? OR owner_phone LIKE ? OR driver_phone LIKE ?
                ORDER BY is_vecv_oem ASC, priority_rank_score DESC
                LIMIT ?
                """,
                (like, like, like, like, like, limit),
            ).fetchall()
        ]
    return {"items": rows}


@protected_router.get("/api/vehicles/{veh_key}")
def vehicle_detail(veh_key: str, campaign_id: int | None = Query(None)) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        row = conn.execute("SELECT * FROM vehicles_master WHERE veh_key = ? OR chassis_no = ?", (veh_key, veh_key)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Vehicle not found")
        v = dict(row)
        ch = v.get("chassis_no") or v["veh_key"]

        visits = [
            dict(r)
            for r in conn.execute(
                "SELECT visit_key, visit_dt, t0_dt, jc_no, jc_type, mileage, mileage_unit, service_advisor, t4_t1_hours, status_of_veh, invoice_no, is_unbilled_walkaway FROM visits WHERE veh_key = ? ORDER BY COALESCE(visit_dt, t0_dt) DESC LIMIT 25",
                (v["veh_key"],),
            ).fetchall()
        ]
        item_summary = conn.execute("SELECT * FROM vehicle_item_intel WHERE chassis_no = ?", (ch,)).fetchone()
        recent_jobs = [
            dict(r)
            for r in conn.execute(
                """
                SELECT jc_no, jc_invoice_dt, order_type_desc, odometer, job_desc, material_desc, item_type, aggregate_name, order_qty, net_val_wo_tax, material_mrp
                FROM item_lines
                WHERE chassis_no = ? AND is_valid_revenue = 1
                ORDER BY jc_invoice_dt DESC, jc_no DESC
                LIMIT 40
                """,
                (ch,),
            ).fetchall()
        ]
        outreach = [
            dict(r)
            for r in conn.execute(
                """
                SELECT o.*, c.name AS campaign_name
                FROM cre_outreach_log o
                LEFT JOIN campaigns c ON o.campaign_id = c.id
                WHERE o.veh_key = ?
                ORDER BY o.call_date DESC, o.id DESC LIMIT 25
                """,
                (v["veh_key"],),
            ).fetchall()
        ]
        # Fetch sibling-truck calls sharing the same phone in the active campaign
        phone_campaign_history: list[dict[str, Any]] = []
        v_phones = [p for p in (v.get("owner_phone"), v.get("driver_phone")) if p]
        if v_phones:
            ph_qs = ",".join("?" for _ in v_phones)
            if campaign_id is not None:
                phone_campaign_history = [
                    dict(r)
                    for r in conn.execute(
                        f"""
                        SELECT o.*, vm.reg_no AS sibling_reg_no
                        FROM cre_outreach_log o
                        LEFT JOIN vehicles_master vm ON o.veh_key = vm.veh_key
                        WHERE o.campaign_id = ? AND o.contact_phone IN ({ph_qs})
                        ORDER BY o.call_date DESC, o.id DESC LIMIT 20
                        """,
                        [campaign_id, *v_phones],
                    ).fetchall()
                ]
        enrich_with_campaign_status(conn, [v], campaign_id=campaign_id)
        fs_rec = conn.execute("SELECT * FROM free_service_opp WHERE chassis_no = ?", (ch,)).fetchone()
        tele_rec = conn.execute("SELECT * FROM telematics_unified WHERE chassis_no = ?", (ch,)).fetchone()
        srm_recs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM srm_leads WHERE chassis_no = ? ORDER BY COALESCE(lead_gen_dt, cal_day, '') DESC, service_due_dt DESC LIMIT 5",
                (ch,),
            ).fetchall()
        ]

        oem_quote = get_oem_lubricant_quote(v.get("platform") or "LD_DIESEL", bool(v.get("is_cng_ev_bus")))
        offers = get_active_offers(conn, campaign_id=campaign_id)
        rec_lang, rec_lang_reason = detect_preferred_language(v, role="owners" if v.get("owner_phone") else "drivers")
        tpl_code = "T8" if v.get("is_cng_ev_bus") else (v.get("recommended_template") or "T1")
        wa_previews = {
            "en": render_template(tpl_code, "en", v, offers=offers),
            "bn": render_template(tpl_code, "bn", v, offers=offers),
            "hi": render_template(tpl_code, "hi", v, offers=offers),
            "t5_en": render_template("T5", "en", v, offers=offers),
            "t5_bn": render_template("T5", "bn", v, offers=offers),
            "t5_hi": render_template("T5", "hi", v, offers=offers),
        }

    return {
        "vehicle": v,
        "visits": visits,
        "item_intel": dict(item_summary) if item_summary else None,
        "recent_item_lines": recent_jobs,
        "free_service": dict(fs_rec) if fs_rec else None,
        "telematics": dict(tele_rec) if tele_rec else None,
        "srm_leads": srm_recs,
        "oem_quote_items": oem_quote,
        "outreach_history": outreach,
        "phone_campaign_history": phone_campaign_history,
        "recommended_lang": rec_lang,
        "recommended_lang_reason": rec_lang_reason,
        "whatsapp_previews": wa_previews,
    }


@protected_router.get("/api/predictable-fs")
def predictable_fs(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    stage: str = Query("ALL"),
    region: str = Query("all"),
    dealer_filter: str = Query("all"),
    search: str = Query(""),
    limit: int = Query(200, ge=1, le=1000),
    campaign_id: int | None = Query(None),
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return get_predictable_next_fs(conn, start_date, end_date, stage, region, dealer_filter, search, limit, campaign_id)


@protected_router.get("/api/pm-vehicles")
def pm_vehicles(
    tab: str = Query("pm_due"),
    segment: str = Query("ALL"),
    fuel: str = Query("ALL"),
    search: str = Query(""),
    limit: int = Query(200, ge=1, le=1000),
    campaign_id: int | None = Query(None),
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        res = get_pm_vehicles(conn, tab, segment, fuel, search, limit, campaign_id)
        res["consumables_forecast_15d"] = get_consumables_forecast(conn, 15)
        return res


@protected_router.get("/api/store/consumables-forecast")
def consumables_forecast(days_ahead: int = Query(15, ge=1, le=60)) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return get_consumables_forecast(conn, days_ahead)


@protected_router.get("/api/srm")
def vecv_srm_dashboard(
    month: str = Query("ALL"),
    tab: str = Query("open"),
    process_type: str = Query("ALL"),
    search: str = Query(""),
    campaign_id: int | None = Query(None),
    limit: int = Query(500, ge=1, le=2000),
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return get_vecv_srm_dashboard(
            conn,
            month=month,
            tab=tab,
            process_type=process_type,
            search=search,
            campaign_id=campaign_id,
            limit=limit,
        )


@protected_router.get("/api/srm/export")
def export_vecv_srm_csv(
    month: str = Query("ALL"),
    tab: str = Query("open"),
    process_type: str = Query("ALL"),
    search: str = Query(""),
    campaign_id: int | None = Query(None),
) -> Response:
    with db_session(DB_PATH) as conn:
        data = get_vecv_srm_dashboard(
            conn,
            month=month,
            tab=tab,
            process_type=process_type,
            search=search,
            campaign_id=campaign_id,
            limit=2000,
        )
    cols = [
        "cal_month", "chassis_no", "reg_no", "customer_name", "owner_phone", "driver_phone",
        "model", "process_type", "service_type", "service_due_dt", "lead_status", "last_call_status",
        "attempts", "booking_taken", "booking_id", "booking_slot", "converted", "jc_ro_no",
        "lost_customer", "telematics_enabled", "last_service_dt", "last_service_km",
        "last_6080_visit_dt", "ltv_6080_inr", "est_ticket_inr", "priority_bucket",
        "newer_pan_india_service", "campaign_outcome", "campaign_notes",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for row in data["items"]:
        writer.writerow(row)
    fname = f"vecv_srm_{month}_{tab}.csv".replace(" ", "_")
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@protected_router.get("/api/adaptive/insights")
def adaptive_insights(campaign_id: int | None = Query(None)) -> dict[str, Any]:
    today = get_ist_today()
    with db_session(DB_PATH) as conn:
        adaptive = compute_adaptive_weights(conn, campaign_id=campaign_id)
        callbacks = get_due_callbacks(conn, today, campaign_id=campaign_id, limit=30)
        suppressed = get_cooldown_suppressed_vehicles(conn, today, campaign_id=campaign_id)
    return {
        "as_of_date": today,
        "campaign_id": campaign_id,
        "adaptive": adaptive,
        "due_callbacks": callbacks,
        "suppressed_count": len(suppressed),
    }


@protected_router.get("/api/call-lists/best-roi")
def best_roi_call_list(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    buckets: str = Query("ALL"),
    exclude_called_days: int = Query(7, ge=0, le=90),
    limit: int = Query(100, ge=5, le=500),
    bundle_by_owner: bool = Query(True),
    campaign_id: int | None = Query(None),
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return get_best_roi_call_list(conn, start_date, end_date, buckets, exclude_called_days, limit, bundle_by_owner, campaign_id)


@protected_router.get("/api/call-lists/best-roi/export")
def best_roi_export_csv(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    buckets: str = Query("ALL"),
    exclude_called_days: int = Query(7, ge=0, le=90),
    limit: int = Query(100, ge=5, le=500),
    bundle_by_owner: bool = Query(True),
    campaign_id: int | None = Query(None),
) -> Response:
    with db_session(DB_PATH) as conn:
        data = get_best_roi_call_list(conn, start_date, end_date, buckets, exclude_called_days, limit, bundle_by_owner, campaign_id)
    buf = io.StringIO()
    cols = [
        "priority_bucket", "target_phone", "target_role", "reg_no", "chassis_no",
        "customer_name", "model", "fleet_bundle_count", "fleet_bundle_regs",
        "conversion_prob", "est_ticket_inr", "expected_roi_inr", "fleet_bundle_roi_inr",
        "roi_trigger", "campaign_outcome", "campaign_notes", "predicted_next_pm_dt", "predicted_next_fs_dt", "recommended_template",
    ]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(data["items"])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="best_roi_calls_{data["start_date"]}_to_{data["end_date"]}.csv"'},
    )


@protected_router.get("/api/call-lists/campaign-optimizer")
def campaign_optimizer(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    daily_cap: int = Query(20, ge=1, le=200),
    focus: str = Query("balanced"),
    include_sundays: bool = Query(True),
    bundle_by_owner: bool = Query(True),
    campaign_id: int | None = Query(None),
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return get_campaign_conversion_optimizer(conn, start_date, end_date, daily_cap, focus, include_sundays, bundle_by_owner, campaign_id)


@protected_router.get("/api/call-lists/campaign-optimizer/export")
def campaign_optimizer_export_csv(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    daily_cap: int = Query(20, ge=1, le=200),
    focus: str = Query("balanced"),
    include_sundays: bool = Query(True),
    bundle_by_owner: bool = Query(True),
    campaign_id: int | None = Query(None),
) -> Response:
    with db_session(DB_PATH) as conn:
        data = get_campaign_conversion_optimizer(conn, start_date, end_date, daily_cap, focus, include_sundays, bundle_by_owner, campaign_id)
    buf = io.StringIO()
    cols = [
        "campaign_day", "assigned_call_date", "day_rank", "priority_bucket",
        "target_phone", "target_role", "reg_no", "chassis_no", "customer_name",
        "model", "fleet_bundle_count", "fleet_bundle_regs",
        "conversion_prob", "est_ticket_inr", "expected_roi_inr", "fleet_bundle_roi_inr",
        "optimizer_reason", "campaign_outcome", "campaign_notes", "recommended_template",
    ]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(data["items"])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="campaign_plan_{data["start_date"]}_to_{data["end_date"]}.csv"'},
    )


@protected_router.post("/api/dispositions")
def log_disposition(payload: DispositionPayload) -> dict[str, Any]:
    cdate = payload.call_date or get_ist_today()
    recal: dict[str, Any] = {}
    with db_session(DB_PATH) as conn:
        vm = conn.execute(
            "SELECT veh_key, chassis_no, priority_bucket, owner_phone, driver_phone FROM vehicles_master WHERE veh_key = ?",
            (payload.veh_key,),
        ).fetchone()
        if not vm:
            raise HTTPException(status_code=404, detail="Vehicle not found")

        c_phone = payload.contact_phone or vm["owner_phone"] or vm["driver_phone"]
        camp_id = payload.campaign_id
        if camp_id is None:
            def_camp = conn.execute("SELECT id FROM campaigns WHERE status='active' ORDER BY id DESC LIMIT 1").fetchone()
            camp_id = def_camp["id"] if def_camp else None

        cur = conn.execute(
            """
            INSERT INTO cre_outreach_log (
                veh_key, chassis_no, campaign_id, contact_phone, call_date, cre_name, bucket, outcome,
                competitor_name, actual_odometer_reported, callback_date, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            """,
            (
                vm["veh_key"],
                vm["chassis_no"],
                camp_id,
                c_phone,
                cdate,
                normalize_cre_name(payload.cre_name),
                payload.bucket or vm["priority_bucket"],
                payload.outcome,
                payload.competitor_name,
                payload.actual_odometer_reported,
                payload.callback_date,
                payload.notes,
            ),
        )
        conn.execute(
            """
            UPDATE vehicles_master
            SET last_call_date = ?, last_disposition = ?, last_callback_date = ?
            WHERE veh_key = ?
            """,
            (cdate, payload.outcome, payload.callback_date, vm["veh_key"]),
        )
        if payload.actual_odometer_reported and payload.actual_odometer_reported > 0:
            recal = recalibrate_vehicle_on_odometer(conn, vm["veh_key"], payload.actual_odometer_reported, cdate)
        if payload.outcome == "Wrong Number":
            bad_ph = c_phone
            if bad_ph:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO phone_blacklist(phone_e164, status, reason, added_by, created_at)
                    VALUES (?, 'suggested', 'Reported Wrong Number by CRE', ?, datetime('now'))
                    """,
                    (bad_ph, payload.cre_name),
                )
                sync_blacklist_to_cloud(conn, bad_ph)
        sync_disposition_to_cloud(conn, int(cur.lastrowid))
    return {"status": "saved", "id": cur.lastrowid, "campaign_id": camp_id, "contact_phone": c_phone, "recalibrated": recal}


@protected_router.get("/api/cre-audit")
def cre_audit_endpoint(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    cre_name: str | None = Query(None),
    campaign_id: int | None = Query(None),
    call_type: str = Query("ALL"),
    outcome: str = Query("ALL"),
    search: str = Query(""),
    limit: int = Query(300, ge=1, le=1000),
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return get_cre_audit_report(
            conn,
            start_date=start_date,
            end_date=end_date,
            cre_name=cre_name,
            campaign_id=campaign_id,
            call_type=call_type,
            outcome=outcome,
            search=search,
            limit=limit,
        )


@protected_router.get("/api/cre-audit/export")
def cre_audit_export_csv(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    cre_name: str | None = Query(None),
    campaign_id: int | None = Query(None),
    call_type: str = Query("ALL"),
    outcome: str = Query("ALL"),
    search: str = Query(""),
) -> Response:
    with db_session(DB_PATH) as conn:
        data = get_cre_audit_report(
            conn,
            start_date=start_date,
            end_date=end_date,
            cre_name=cre_name,
            campaign_id=campaign_id,
            call_type=call_type,
            outcome=outcome,
            search=search,
            limit=5000,
        )
    buf = io.StringIO()
    cols = [
        "call_date", "logged_at_ist", "cre_name", "call_type", "outcome",
        "reg_no", "chassis_no", "customer_name", "contact_phone", "bucket",
        "callback_date", "notes", "gap_sec_from_prev", "is_rapid_burst", "campaign_name",
    ]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(data["items"])
    fname = f"cre_audit_{data['start_date']}_to_{data['end_date']}.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@protected_router.get("/api/dispositions")
def list_dispositions(limit: int = Query(100, ge=1, le=500), campaign_id: int | None = Query(None)) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        if campaign_id is not None:
            rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT o.*, v.reg_no, v.customer_name, v.model
                    FROM cre_outreach_log o
                    LEFT JOIN vehicles_master v ON o.veh_key = v.veh_key
                    WHERE o.campaign_id = ?
                    ORDER BY o.id DESC LIMIT ?
                    """,
                    (campaign_id, limit),
                ).fetchall()
            ]
        else:
            rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT o.*, v.reg_no, v.customer_name, v.model
                    FROM cre_outreach_log o
                    LEFT JOIN vehicles_master v ON o.veh_key = v.veh_key
                    ORDER BY o.id DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            ]
    return {"items": rows}


@protected_router.get("/api/blacklist")
def list_blacklist() -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM phone_blacklist ORDER BY status ASC, created_at DESC").fetchall()]
        # Count impacted vehicles per phone across raw sources
        for r in rows:
            ph = r["phone_e164"]
            cnt = conn.execute(
                """
                SELECT COUNT(DISTINCT ch) FROM (
                    SELECT chassis_no AS ch FROM free_service_opp WHERE owner_phone = ?
                    UNION ALL
                    SELECT chassis_no AS ch FROM vehicle_item_intel WHERE customer_phone = ?
                    UNION ALL
                    SELECT chassis_no AS ch FROM telematics_unified WHERE owner_phone = ? OR driver_phone = ?
                    UNION ALL
                    SELECT veh_key AS ch FROM visits WHERE driver_phone = ?
                )
                """,
                (ph, ph, ph, ph, ph),
            ).fetchone()[0]
            r["impacted_vehicles"] = cnt
    return {"items": rows}


@protected_router.post("/api/blacklist")
def add_to_blacklist(payload: BlacklistPayload) -> dict[str, Any]:
    e164 = normalize_phone(payload.phone)
    if not e164:
        # Allow blacklisting raw 10-digit/12-digit staff numbers even if non-standard
        digits = "".join(ch for ch in payload.phone if ch.isdigit())
        if len(digits) == 10:
            e164 = "91" + digits
        elif len(digits) == 12 and digits.startswith("91"):
            e164 = digits
        else:
            raise HTTPException(status_code=400, detail="Enter a valid 10-digit or 91XXXXXXXXXX Indian mobile number.")

    with db_session(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO phone_blacklist(phone_e164, status, reason, added_by, created_at)
            VALUES (?, 'active', ?, ?, datetime('now'))
            ON CONFLICT(phone_e164) DO UPDATE SET
                status='active', reason=excluded.reason, added_by=excluded.added_by
            """,
            (e164, payload.reason, payload.added_by),
        )
        refresh_stats = refresh_after_blacklist_change(conn)
        sync_blacklist_to_cloud(conn, e164)
    return {"status": "blacklisted", "phone_e164": e164, "refresh": refresh_stats}


@protected_router.patch("/api/blacklist/{phone}")
def update_blacklist_status(phone: str, payload: BlacklistActionPayload) -> dict[str, Any]:
    if payload.status not in ("active", "dismissed", "suggested"):
        raise HTTPException(status_code=400, detail="Invalid status")
    with db_session(DB_PATH) as conn:
        row = conn.execute("SELECT phone_e164 FROM phone_blacklist WHERE phone_e164 = ?", (phone,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Phone not found in blacklist")
        if payload.reason:
            conn.execute("UPDATE phone_blacklist SET status = ?, reason = ? WHERE phone_e164 = ?", (payload.status, payload.reason, phone))
        else:
            conn.execute("UPDATE phone_blacklist SET status = ? WHERE phone_e164 = ?", (payload.status, phone))
        refresh_stats = refresh_after_blacklist_change(conn)
        sync_blacklist_to_cloud(conn, phone)
    return {"status": payload.status, "phone_e164": phone, "refresh": refresh_stats}


@protected_router.delete("/api/blacklist/{phone}")
def remove_from_blacklist(phone: str) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        conn.execute("DELETE FROM phone_blacklist WHERE phone_e164 = ?", (phone,))
        refresh_stats = refresh_after_blacklist_change(conn)
    delete_blacklist_from_cloud(phone)
    return {"status": "removed", "phone_e164": phone, "refresh": refresh_stats}


@protected_router.post("/api/blacklist/refresh")
def force_refresh_lists() -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        refresh_stats = refresh_after_blacklist_change(conn)
    return {"status": "refreshed", **refresh_stats}


@protected_router.get("/api/whatsapp/offers")
def get_whatsapp_offers(campaign_id: int | None = Query(None)) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return get_active_offers(conn, campaign_id=campaign_id)


@protected_router.put("/api/whatsapp/offers")
def update_whatsapp_offers(payload: OfferSettingsPayload) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        try:
            saved = save_active_offers(conn, payload.model_dump(), campaign_id=payload.campaign_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        sync_app_setting_to_cloud(conn, OFFERS_SETTINGS_KEY)
        if payload.campaign_id is not None:
            sync_campaign_to_cloud(conn, payload.campaign_id)
    return {"status": "saved", "offers": saved}


@protected_router.get("/api/whatsapp/bulk-queue")
def whatsapp_bulk_queue(
    source: str = Query("pm_major"),
    bucket: str = Query("ALL"),
    focus: str = Query("pm_major"),
    queue_type: str = Query("owners"),
    lang: str = Query("auto"),
    limit: int = Query(50, ge=1, le=250),
    skip_already_sent: bool = Query(True),
    campaign_id: int | None = Query(None),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
) -> dict[str, Any]:
    if queue_type not in ("owners", "drivers"):
        raise HTTPException(status_code=400, detail="queue_type must be 'owners' or 'drivers'")
    with db_session(DB_PATH) as conn:
        return build_bulk_whatsapp_queue(
            conn,
            source=source,
            bucket=bucket,
            focus=focus,
            queue_type=queue_type,
            lang=lang,
            limit=limit,
            skip_already_sent=skip_already_sent,
            campaign_id=campaign_id,
            start_date=start_date,
            end_date=end_date,
        )


@protected_router.get("/api/whatsapp/bulk-queue/export")
def export_whatsapp_bulk_queue_csv(
    source: str = Query("pm_major"),
    bucket: str = Query("ALL"),
    focus: str = Query("pm_major"),
    queue_type: str = Query("owners"),
    lang: str = Query("auto"),
    limit: int = Query(50, ge=1, le=250),
    skip_already_sent: bool = Query(True),
    campaign_id: int | None = Query(None),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
) -> Response:
    if queue_type not in ("owners", "drivers"):
        raise HTTPException(status_code=400, detail="queue_type must be 'owners' or 'drivers'")
    with db_session(DB_PATH) as conn:
        data = build_bulk_whatsapp_queue(
            conn,
            source=source,
            bucket=bucket,
            focus=focus,
            queue_type=queue_type,
            lang=lang,
            limit=limit,
            skip_already_sent=skip_already_sent,
            campaign_id=campaign_id,
            start_date=start_date,
            end_date=end_date,
        )
    buf = io.StringIO()
    cols = [
        "phone_e164", "role", "lang", "lang_reason", "priority_bucket", "template_code", "is_cng_ev_bus",
        "veh_key", "chassis_no", "reg_no", "customer_name", "model",
        "est_ticket_inr", "already_sent", "message_text", "wa_me_url",
    ]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(data["items"])
    fname = f"wa_bulk_{source}_{queue_type}_{lang}.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@protected_router.post("/api/whatsapp/bulk-log")
def log_bulk_whatsapp(payload: BulkLogPayload) -> dict[str, Any]:
    if not payload.items:
        return {"status": "ok", "logged": 0, "ids": []}
    cdate = get_ist_today()
    logged_ids: list[int] = []
    with db_session(DB_PATH) as conn:
        camp_id = payload.campaign_id
        if camp_id is None:
            dc = conn.execute("SELECT id FROM campaigns WHERE status='active' ORDER BY id DESC LIMIT 1").fetchone()
            camp_id = dc["id"] if dc else None
        for it in payload.items:
            vm = conn.execute(
                "SELECT veh_key, chassis_no, priority_bucket, last_disposition FROM vehicles_master WHERE veh_key = ?",
                (it.veh_key,),
            ).fetchone()
            if not vm:
                continue
            cur = conn.execute(
                """
                INSERT INTO cre_outreach_log (
                    veh_key, chassis_no, campaign_id, contact_phone, call_date, cre_name, bucket, outcome,
                    notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'WhatsApp Sent', ?, datetime('now'))
                """,
                (
                    vm["veh_key"],
                    vm["chassis_no"],
                    camp_id,
                    it.phone_e164,
                    cdate,
                    normalize_cre_name(payload.cre_name or "Sefali"),
                    it.bucket or vm["priority_bucket"],
                    f"Bulk WA ({it.template_code}/{(it.lang or payload.lang).upper()})",
                ),
            )
            did = int(cur.lastrowid)
            logged_ids.append(did)
            # Only populate summary if no phone call disposition exists yet (never overwrite Booked/Callback)
            if not vm["last_disposition"]:
                conn.execute(
                    "UPDATE vehicles_master SET last_call_date=?, last_disposition='WhatsApp Sent' WHERE veh_key=?",
                    (cdate, vm["veh_key"]),
                )
            sync_disposition_to_cloud(conn, did)
    return {"status": "logged", "logged": len(logged_ids), "campaign_id": camp_id, "ids": logged_ids}


@protected_router.get("/api/whatsapp/export/{queue_type}")
def download_whatsapp_csv(
    queue_type: str,
    bucket: str = Query("ALL"),
    lang: str = Query("en"),
    campaign_id: int | None = Query(None),
) -> Response:
    if queue_type not in ("owners", "drivers"):
        raise HTTPException(status_code=400, detail="queue_type must be 'owners' or 'drivers'")
    with db_session(DB_PATH) as conn:
        csv_data = export_whatsapp_csv(conn, queue_type=queue_type, bucket=bucket, lang=lang, campaign_id=campaign_id)
    fname = f"wa_fleet_{queue_type}_{bucket.lower()}_{lang}.csv"
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@protected_router.get("/api/whatsapp/preview/{veh_key}")
def whatsapp_preview(
    veh_key: str,
    template: str = Query("T1"),
    lang: str = Query("auto"),
    role: str = Query("owners"),
    campaign_id: int | None = Query(None),
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        row = conn.execute("SELECT * FROM vehicles_master WHERE veh_key = ?", (veh_key,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Vehicle not found")
        offers = get_active_offers(conn, campaign_id=campaign_id)
        return render_template(template, lang, dict(row), offers=offers, role=role)


@protected_router.get("/api/reports/daily-whatsapp")
def daily_whatsapp_report(
    report_date: str | None = Query(None),
    mode: str = Query("compact"),
    recipient_phone: str | None = Query(None),
    campaign_id: int | None = Query(None),
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return generate_daily_authority_report(conn, report_date=report_date, mode=mode, recipient_phone=recipient_phone, campaign_id=campaign_id)


@protected_router.get("/api/entities")
def list_entities(search: str = Query(""), limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    where = ["1=1"]
    params: list[Any] = []
    if search.strip():
        like = f"%{search.strip()}%"
        where.append("(display_name LIKE ? OR sap_codes LIKE ? OR primary_phone LIKE ?)")
        params.extend([like, like, like])
    with db_session(DB_PATH) as conn:
        fleets = [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM customers_master WHERE {' AND '.join(where)} ORDER BY ltv_6080_inr DESC, vehicle_count DESC LIMIT ?",
                [*params, limit],
            ).fetchall()
        ]
        candidates = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM entity_merge_candidates WHERE status='pending' ORDER BY similarity DESC LIMIT 50"
            ).fetchall()
        ]
    return {"fleets": fleets, "merge_candidates": candidates}


@protected_router.post("/api/entities/merge")
def approve_entity_merge(payload: EntityMergePayload) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        conn.execute(
            "UPDATE entity_merge_candidates SET status='approved', resolved_at=datetime('now') WHERE id=?",
            (payload.candidate_id,),
        )
        sync_entity_merge_to_cloud(conn, payload.candidate_id)
        summary = rebuild_customers_and_vehicles(conn)
    return {"status": "merged", "summary": summary}


@protected_router.post("/api/entities/reject")
def reject_entity_merge(payload: EntityMergePayload) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        conn.execute(
            "UPDATE entity_merge_candidates SET status='rejected', resolved_at=datetime('now') WHERE id=?",
            (payload.candidate_id,),
        )
        sync_entity_merge_to_cloud(conn, payload.candidate_id)
    return {"status": "rejected"}


@app.post("/api/etl/upload")
async def upload_and_ingest(
    file_type: str = Form(...),
    file: UploadFile = File(...),
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    dest = UPLOADS_DIR / (file.filename or f"{file_type}.dat")
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    res = ingest_single_source(file_type, dest, DB_PATH)
    if is_cloud_enabled():
        res["cloud_snapshot"] = push_db_snapshot_to_cloud(DB_PATH)
    return res


@app.post("/api/etl/rebuild")
def rebuild_all_etl(_admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    res = run_full_etl(BASE_DIR, DB_PATH)
    if is_cloud_enabled():
        res["cloud_snapshot"] = push_db_snapshot_to_cloud(DB_PATH)
    return res


app.include_router(protected_router)


# Serve React SPA build if present
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
