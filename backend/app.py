"""FastAPI application for Deshpriya Engineering (6080) CRM Web App."""
from __future__ import annotations

import csv
import io
from pathlib import Path
import shutil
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
    is_cloud_enabled,
    push_db_snapshot_to_cloud,
    restore_from_cloud_on_startup,
    sync_blacklist_to_cloud,
    sync_disposition_to_cloud,
    sync_entity_merge_to_cloud,
    sync_user_to_cloud,
)
from backend.adaptive import (
    compute_adaptive_weights,
    get_cooldown_suppressed_vehicles,
    get_due_callbacks,
    recalibrate_vehicle_on_odometer,
)
from backend.analytics import (
    get_best_roi_call_list,
    get_campaign_conversion_optimizer,
    get_consumables_forecast,
    get_pm_vehicles,
    get_predictable_next_fs,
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
    export_whatsapp_csv,
    generate_daily_authority_report,
    get_ist_lock_status,
    render_template,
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
    bucket: str | None = None
    outcome: str
    competitor_name: str | None = None
    actual_odometer_reported: float | None = None
    callback_date: str | None = None
    notes: str | None = None
    call_date: str | None = None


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
    return {"status": "ok", "dealer_code": "6080", "cloud_sync": is_cloud_enabled()}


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


@protected_router.get("/api/dashboard/summary")
def dashboard_summary() -> dict[str, Any]:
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

        outreach_row = conn.execute(
            """
            SELECT COUNT(*) AS total_calls,
                   SUM(CASE WHEN outcome='Booked' THEN 1 ELSE 0 END) AS total_booked,
                   SUM(CASE WHEN verified_conversion_jc_no IS NOT NULL THEN 1 ELSE 0 END) AS verified_conversions,
                   COALESCE(SUM(recovered_revenue_inr), 0) AS recovered_revenue_inr
            FROM cre_outreach_log
            """
        ).fetchone()

        bl_pending = conn.execute("SELECT COUNT(*) FROM phone_blacklist WHERE status='suggested'").fetchone()[0]
        bl_active = conn.execute("SELECT COUNT(*) FROM phone_blacklist WHERE status='active'").fetchone()[0]
        due_callbacks = get_due_callbacks(conn, SNAPSHOT_DATE, limit=15)
        adaptive = compute_adaptive_weights(conn)
        ingests = [
            dict(r)
            for r in conn.execute("SELECT source_name, rows_upserted, delta_rows, run_at, duration_sec FROM ingest_runs ORDER BY id DESC LIMIT 6").fetchall()
        ]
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
        "ist_lock": get_ist_lock_status(),
        "cres": DEFAULT_CRES,
        "kpis": dict(counts) if counts else {},
        "revenue": dict(rev_row) if rev_row else {},
        "item_report": dict(item_row) if item_row else {},
        "outreach": dict(outreach_row) if outreach_row else {},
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
        where.append("(last_disposition IS NULL OR last_disposition NOT IN ('Booked', 'Vehicle Sold'))")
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
    return {"bucket": b, "cre_cap": cre_cap, "total_matching": total, "count": len(rows), "items": rows}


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
def vehicle_detail(veh_key: str) -> dict[str, Any]:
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
                "SELECT * FROM cre_outreach_log WHERE veh_key = ? ORDER BY call_date DESC, id DESC LIMIT 20",
                (v["veh_key"],),
            ).fetchall()
        ]
        fs_rec = conn.execute("SELECT * FROM free_service_opp WHERE chassis_no = ?", (ch,)).fetchone()
        tele_rec = conn.execute("SELECT * FROM telematics_unified WHERE chassis_no = ?", (ch,)).fetchone()

        oem_quote = get_oem_lubricant_quote(v.get("platform") or "LD_DIESEL", bool(v.get("is_cng_ev_bus")))
        tpl_code = "T8" if v.get("is_cng_ev_bus") else (v.get("recommended_template") or "T1")
        wa_previews = {
            "en": render_template(tpl_code, "en", v),
            "bn": render_template(tpl_code, "bn", v),
            "hi": render_template(tpl_code, "hi", v),
        }
        if tpl_code == "T4":
            wa_previews["t5_en"] = render_template("T5", "en", v)
            wa_previews["t5_bn"] = render_template("T5", "bn", v)

    return {
        "vehicle": v,
        "visits": visits,
        "item_intel": dict(item_summary) if item_summary else None,
        "recent_item_lines": recent_jobs,
        "free_service": dict(fs_rec) if fs_rec else None,
        "telematics": dict(tele_rec) if tele_rec else None,
        "oem_quote_items": oem_quote,
        "outreach_history": outreach,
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
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return get_predictable_next_fs(conn, start_date, end_date, stage, region, dealer_filter, search, limit)


@protected_router.get("/api/pm-vehicles")
def pm_vehicles(
    tab: str = Query("pm_due"),
    segment: str = Query("ALL"),
    fuel: str = Query("ALL"),
    search: str = Query(""),
    limit: int = Query(200, ge=1, le=1000),
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        res = get_pm_vehicles(conn, tab, segment, fuel, search, limit)
        res["consumables_forecast_15d"] = get_consumables_forecast(conn, 15)
        return res


@protected_router.get("/api/store/consumables-forecast")
def consumables_forecast(days_ahead: int = Query(15, ge=1, le=60)) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return get_consumables_forecast(conn, days_ahead)


@protected_router.get("/api/adaptive/insights")
def adaptive_insights() -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        adaptive = compute_adaptive_weights(conn)
        callbacks = get_due_callbacks(conn, SNAPSHOT_DATE, limit=30)
        suppressed = get_cooldown_suppressed_vehicles(conn, SNAPSHOT_DATE)
    return {
        "as_of_date": SNAPSHOT_DATE,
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
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return get_best_roi_call_list(conn, start_date, end_date, buckets, exclude_called_days, limit, bundle_by_owner)


@protected_router.get("/api/call-lists/best-roi/export")
def best_roi_export_csv(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    buckets: str = Query("ALL"),
    exclude_called_days: int = Query(7, ge=0, le=90),
    limit: int = Query(100, ge=5, le=500),
    bundle_by_owner: bool = Query(True),
) -> Response:
    with db_session(DB_PATH) as conn:
        data = get_best_roi_call_list(conn, start_date, end_date, buckets, exclude_called_days, limit, bundle_by_owner)
    buf = io.StringIO()
    cols = [
        "priority_bucket", "target_phone", "target_role", "reg_no", "chassis_no",
        "customer_name", "model", "fleet_bundle_count", "fleet_bundle_regs",
        "conversion_prob", "est_ticket_inr", "expected_roi_inr", "fleet_bundle_roi_inr",
        "roi_trigger", "predicted_next_pm_dt", "predicted_next_fs_dt", "recommended_template",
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
    daily_cap: int = Query(20, ge=5, le=100),
    focus: str = Query("balanced"),
    include_sundays: bool = Query(True),
    bundle_by_owner: bool = Query(True),
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return get_campaign_conversion_optimizer(conn, start_date, end_date, daily_cap, focus, include_sundays, bundle_by_owner)


@protected_router.get("/api/call-lists/campaign-optimizer/export")
def campaign_optimizer_export_csv(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    daily_cap: int = Query(20, ge=5, le=100),
    focus: str = Query("balanced"),
    include_sundays: bool = Query(True),
    bundle_by_owner: bool = Query(True),
) -> Response:
    with db_session(DB_PATH) as conn:
        data = get_campaign_conversion_optimizer(conn, start_date, end_date, daily_cap, focus, include_sundays, bundle_by_owner)
    buf = io.StringIO()
    cols = [
        "campaign_day", "assigned_call_date", "day_rank", "priority_bucket",
        "target_phone", "target_role", "reg_no", "chassis_no", "customer_name",
        "model", "fleet_bundle_count", "fleet_bundle_regs",
        "conversion_prob", "est_ticket_inr", "expected_roi_inr", "fleet_bundle_roi_inr",
        "optimizer_reason", "recommended_template",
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
    cdate = payload.call_date or SNAPSHOT_DATE
    recal: dict[str, Any] = {}
    with db_session(DB_PATH) as conn:
        vm = conn.execute(
            "SELECT veh_key, chassis_no, priority_bucket, owner_phone, driver_phone FROM vehicles_master WHERE veh_key = ?",
            (payload.veh_key,),
        ).fetchone()
        if not vm:
            raise HTTPException(status_code=404, detail="Vehicle not found")

        cur = conn.execute(
            """
            INSERT INTO cre_outreach_log (
                veh_key, chassis_no, call_date, cre_name, bucket, outcome,
                competitor_name, actual_odometer_reported, callback_date, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            """,
            (
                vm["veh_key"],
                vm["chassis_no"],
                cdate,
                payload.cre_name,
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
            bad_ph = vm["owner_phone"] or vm["driver_phone"]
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
    return {"status": "saved", "id": cur.lastrowid, "recalibrated": recal}


@protected_router.get("/api/dispositions")
def list_dispositions(limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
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


@protected_router.get("/api/whatsapp/export/{queue_type}")
def download_whatsapp_csv(
    queue_type: str,
    bucket: str = Query("ALL"),
    lang: str = Query("en"),
) -> Response:
    if queue_type not in ("owners", "drivers"):
        raise HTTPException(status_code=400, detail="queue_type must be 'owners' or 'drivers'")
    with db_session(DB_PATH) as conn:
        csv_data = export_whatsapp_csv(conn, queue_type=queue_type, bucket=bucket, lang=lang)
    fname = f"wa_fleet_{queue_type}_{bucket.lower()}_{lang}.csv"
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@protected_router.get("/api/whatsapp/preview/{veh_key}")
def whatsapp_preview(veh_key: str, template: str = Query("T1"), lang: str = Query("en")) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        row = conn.execute("SELECT * FROM vehicles_master WHERE veh_key = ?", (veh_key,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Vehicle not found")
        return render_template(template, lang, dict(row))


@protected_router.get("/api/reports/daily-whatsapp")
def daily_whatsapp_report(
    report_date: str | None = Query(None),
    mode: str = Query("compact"),
    recipient_phone: str | None = Query(None),
) -> dict[str, Any]:
    with db_session(DB_PATH) as conn:
        return generate_daily_authority_report(conn, report_date=report_date, mode=mode, recipient_phone=recipient_phone)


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
