"""Adaptive learning, call-hygiene cooldowns, due callbacks, and live odometer recalibration."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
import math
import re
import sqlite3
from typing import Any

from backend.config import SNAPSHOT_DATE
from backend.schedules import (
    PLATFORM_SPECS,
    get_fs_targets,
    get_major_interval_km,
    get_pm_interval_km,
)
from backend.whatsapp import get_ist_now, get_ist_today

WHATSAPP_OUTCOMES = {"WhatsApp Sent"}
UNCONNECTED_CALL_OUTCOMES = {"Not Reachable", "Wrong Number"}
POSITIVE_OUTCOMES = {"Booked", "Service Done - 6080"}


def normalize_cre_name(name: str | None) -> str:
    """Unify variants like 'Sefali', 'sefali', 'Sefali (CRE)' -> 'Sefali'."""
    s = (name or "").strip()
    s = re.sub(r"\s*\([^)]*\)\s*$", "", s)
    s = " ".join(s.split())
    if not s:
        return "Unknown"
    if s.islower() or s.isupper():
        return s.title()
    return s


def classify_outreach_outcome(outcome: str | None) -> str:
    """Classify outreach log row into 'whatsapp', 'attempted_only', or 'connected' (actual talked call)."""
    out = (outcome or "").strip()
    if out in WHATSAPP_OUTCOMES:
        return "whatsapp"
    if out in UNCONNECTED_CALL_OUTCOMES:
        return "attempted_only"
    return "connected"


def _utc_str_to_ist_dt(ts: str | None) -> datetime | None:
    if not ts:
        return None
    s = ts.strip().replace("T", " ")[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            dt_utc = datetime.strptime(s, fmt)
            return dt_utc + timedelta(hours=5, minutes=30)
        except ValueError:
            continue
    return None


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d")
    except ValueError:
        return None


def _days_between(d1: str | None, d2: str | None) -> int | None:
    a, b = _parse_dt(d1), _parse_dt(d2)
    if not a or not b:
        return None
    return (b - a).days


def _add_days(d: str, days: float | int) -> str:
    dt = datetime.strptime(d[:10], "%Y-%m-%d") + timedelta(days=int(round(days)))
    return dt.strftime("%Y-%m-%d")


def compute_adaptive_weights(conn: sqlite3.Connection, campaign_id: int | None = None) -> dict[str, Any]:
    """Compute Beta-Binomial Empirical Bayes conversion adjustments per bucket from real outcomes."""
    prior_alpha = 6.0
    prior_beta = 14.0
    prior_mean = prior_alpha / (prior_alpha + prior_beta)  # 0.30 baseline
    prior_logit = math.log(prior_mean / (1.0 - prior_mean))

    if campaign_id is not None:
        rows = conn.execute(
            """
            SELECT bucket, cre_name, outcome, competitor_name, verified_conversion_jc_no, recovered_revenue_inr
            FROM cre_outreach_log
            WHERE campaign_id = ?
            """,
            (campaign_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT bucket, cre_name, outcome, competitor_name, verified_conversion_jc_no, recovered_revenue_inr
            FROM cre_outreach_log
            """
        ).fetchall()

    b_stats: dict[str, dict[str, Any]] = {
        b: {"calls": 0, "reached": 0, "successes": 0, "booked": 0, "verified": 0, "revenue": 0.0}
        for b in ("P1", "P2", "P3", "P4", "P5")
    }
    cre_stats: dict[str, dict[str, Any]] = {}
    objections: dict[str, int] = defaultdict(int)

    for r in rows:
        out = r["outcome"] or ""
        ctype = classify_outreach_outcome(out)
        if ctype == "whatsapp":
            continue
        b = r["bucket"] or "P3"
        if b not in b_stats:
            b_stats[b] = {"calls": 0, "reached": 0, "successes": 0, "booked": 0, "verified": 0, "revenue": 0.0}
        st = b_stats[b]
        st["calls"] += 1
        is_booked = out == "Booked"
        is_service_done = out == "Service Done - 6080"
        is_verified = bool(r["verified_conversion_jc_no"])
        is_reached = ctype == "connected"
        if is_reached:
            st["reached"] += 1
        if is_booked:
            st["booked"] += 1
        if is_verified:
            st["verified"] += 1
            st["revenue"] += float(r["recovered_revenue_inr"] or 0.0)
        if is_booked or is_service_done or is_verified:
            st["successes"] += 1

        if out.startswith("Servicing Elsewhere"):
            lbl = (r["competitor_name"] or out).strip()
            objections[lbl] += 1

        cre = normalize_cre_name(r["cre_name"])
        if cre not in cre_stats:
            cre_stats[cre] = {
                "cre_name": cre,
                "calls": 0,
                "attempted": 0,
                "connected": 0,
                "booked": 0,
                "service_done_6080": 0,
                "verified": 0,
                "revenue": 0.0,
            }
        cre_stats[cre]["calls"] += 1
        cre_stats[cre]["attempted"] += 1
        if is_reached:
            cre_stats[cre]["connected"] += 1
        if is_booked:
            cre_stats[cre]["booked"] += 1
        if is_service_done:
            cre_stats[cre]["service_done_6080"] += 1
        if is_verified:
            cre_stats[cre]["verified"] += 1
            cre_stats[cre]["revenue"] += float(r["recovered_revenue_inr"] or 0.0)

    bucket_weights: dict[str, dict[str, Any]] = {}
    for b, st in b_stats.items():
        n = st["reached"]
        k = st["successes"]
        post_mean = (prior_alpha + k) / (prior_alpha + prior_beta + n)
        post_logit = math.log(post_mean / max(1e-6, 1.0 - post_mean))
        delta_logit = round(max(-0.55, min(0.55, post_logit - prior_logit)), 3)
        bucket_weights[b] = {
            **st,
            "empirical_rate": round(k / n, 3) if n > 0 else round(prior_mean, 3),
            "smoothed_rate": round(post_mean, 3),
            "delta_logit": delta_logit,
        }

    top_objections = sorted(
        [{"reason": k, "count": v} for k, v in objections.items()],
        key=lambda x: x["count"],
        reverse=True,
    )
    cre_board = sorted(cre_stats.values(), key=lambda x: (x["verified"], x["booked"], x["calls"]), reverse=True)

    return {
        "bucket_weights": bucket_weights,
        "objections": top_objections,
        "cre_leaderboard": cre_board,
    }


def get_due_callbacks(
    conn: sqlite3.Connection,
    as_of_date: str | None = None,
    campaign_id: int | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Return vehicles whose latest disposition (in active campaign) is Callback Scheduled with callback_date <= as_of_date."""
    ref_dt = as_of_date or get_ist_today()
    params: list[Any] = []
    camp_sql = ""
    if campaign_id is not None:
        camp_sql = "WHERE o.campaign_id = ?"
        params.append(campaign_id)

    rows = conn.execute(
        f"""
        SELECT o.veh_key, o.call_date, o.outcome, o.callback_date, o.notes, o.cre_name, o.contact_phone,
               v.chassis_no, v.reg_no, v.customer_name, v.model, v.priority_bucket,
               v.owner_phone, v.driver_phone, v.est_ticket_inr, v.action_reason
        FROM cre_outreach_log o
        JOIN vehicles_master v ON o.veh_key = v.veh_key
        {camp_sql}
        ORDER BY o.call_date DESC, o.id DESC
        """,
        params,
    ).fetchall()

    latest_by_veh: dict[str, dict[str, Any]] = {}
    for r in rows:
        vk = r["veh_key"]
        if vk not in latest_by_veh:
            latest_by_veh[vk] = dict(r)

    due: list[dict[str, Any]] = []
    for vk, item in latest_by_veh.items():
        if item["outcome"] == "Callback Scheduled" and item.get("callback_date") and item["callback_date"] <= ref_dt:
            if item.get("owner_phone") or item.get("driver_phone"):
                item["last_call_date"] = item["call_date"]
                item["last_callback_date"] = item["callback_date"]
                due.append(item)

    due.sort(key=lambda x: (x.get("callback_date") or "", -(x.get("est_ticket_inr") or 0)))
    return due[:limit]


def get_cooldown_suppressed_vehicles(
    conn: sqlite3.Connection,
    as_of_date: str | None = None,
    campaign_id: int | None = None,
) -> dict[str, str]:
    """Return veh_key -> suppression reason. Vehicle Sold is global; other cooldowns scope to campaign_id + phone."""
    ref_dt = as_of_date or get_ist_today()
    suppressed: dict[str, str] = {}

    # 1. Global permanent suppression for Vehicle Sold across ALL campaigns
    for r in conn.execute("SELECT DISTINCT veh_key FROM cre_outreach_log WHERE outcome = 'Vehicle Sold'").fetchall():
        suppressed[r["veh_key"]] = "Vehicle Sold"

    # 2. Fetch campaign-scoped outreach logs
    params: list[Any] = []
    camp_sql = ""
    if campaign_id is not None:
        camp_sql = "WHERE o.campaign_id = ?"
        params.append(campaign_id)

    logs_by_veh: dict[str, list[dict[str, Any]]] = defaultdict(list)
    phone_latest: dict[str, dict[str, Any]] = {}
    for r in conn.execute(
        f"""
        SELECT o.veh_key, o.call_date, o.outcome, o.callback_date, o.contact_phone,
               v.owner_phone, v.driver_phone
        FROM cre_outreach_log o
        JOIN vehicles_master v ON o.veh_key = v.veh_key
        {camp_sql}
        ORDER BY o.call_date DESC, o.id DESC
        """,
        params,
    ).fetchall():
        d = dict(r)
        logs_by_veh[d["veh_key"]].append(d)
        ph = d.get("contact_phone") or d.get("owner_phone") or d.get("driver_phone")
        if ph and ph not in phone_latest:
            phone_latest[ph] = d

    for vk, logs in logs_by_veh.items():
        if vk in suppressed:
            continue
        latest = logs[0]
        out = latest["outcome"]
        cdate = latest["call_date"]
        age = _days_between(cdate, ref_dt)
        age = age if age is not None else 999

        if out == "Booked" and age <= 30:
            suppressed[vk] = f"Already Booked ({cdate})"
        elif out == "Service Done - 6080" and age <= 60:
            suppressed[vk] = f"Service Done at 6080 ({cdate})"
        elif out == "Callback Scheduled" and latest.get("callback_date") and latest["callback_date"] > ref_dt:
            suppressed[vk] = f"Scheduled for {latest['callback_date']}"
        elif out.startswith("Servicing Elsewhere") and age <= 45:
            suppressed[vk] = f"Competitor cooldown ({age}d ago)"
        elif out == "Wrong Number" and not latest.get("owner_phone") and not latest.get("driver_phone"):
            suppressed[vk] = "Wrong Number (no valid phone)"
        elif out == "Not Reachable":
            recent_nr = sum(
                1
                for lg in logs[:4]
                if lg["outcome"] == "Not Reachable" and (_days_between(lg["call_date"], ref_dt) or 999) <= 30
            )
            if age <= 3 or recent_nr >= 3:
                suppressed[vk] = f"Not Reachable cooldown ({recent_nr}x)"

    # 3. Also suppress sibling vehicles sharing a phone already Booked / future Callback in this campaign
    active_phone_blocks = {
        ph: info
        for ph, info in phone_latest.items()
        if (info["outcome"] == "Booked" and (_days_between(info["call_date"], ref_dt) or 999) <= 30)
        or (info["outcome"] == "Callback Scheduled" and info.get("callback_date") and info["callback_date"] > ref_dt)
    }
    if active_phone_blocks:
        ph_list = list(active_phone_blocks.keys())
        placeholders = ",".join("?" for _ in ph_list)
        for vr in conn.execute(
            f"SELECT veh_key, owner_phone, driver_phone FROM vehicles_master WHERE owner_phone IN ({placeholders}) OR driver_phone IN ({placeholders})",
            [*ph_list, *ph_list],
        ).fetchall():
            vk = vr["veh_key"]
            if vk in suppressed:
                continue
            hit = active_phone_blocks.get(vr["owner_phone"]) or active_phone_blocks.get(vr["driver_phone"])
            if hit:
                if hit["outcome"] == "Booked":
                    suppressed[vk] = f"Phone already Booked ({hit['call_date']})"
                else:
                    suppressed[vk] = f"Phone callback on {hit['callback_date']}"

    return suppressed


def enrich_with_campaign_status(
    conn: sqlite3.Connection,
    items: list[dict[str, Any]],
    campaign_id: int | None = None,
) -> list[dict[str, Any]]:
    """Attach system-wide call status & remarks for both veh_key and contact_phone inside the active campaign."""
    if not items:
        return items

    sold_vehs = {
        r["veh_key"]
        for r in conn.execute("SELECT DISTINCT veh_key FROM cre_outreach_log WHERE outcome = 'Vehicle Sold'").fetchall()
    }

    params: list[Any] = []
    camp_sql = ""
    if campaign_id is not None:
        camp_sql = "WHERE campaign_id = ?"
        params.append(campaign_id)

    by_veh: dict[str, dict[str, Any]] = {}
    veh_counts: dict[str, int] = defaultdict(int)
    by_phone: dict[str, dict[str, Any]] = {}
    phone_counts: dict[str, int] = defaultdict(int)

    for r in conn.execute(
        f"""
        SELECT veh_key, contact_phone, call_date, cre_name, outcome, callback_date, notes,
               verified_conversion_jc_no, recovered_revenue_inr
        FROM cre_outreach_log
        {camp_sql}
        ORDER BY call_date DESC, id DESC
        """,
        params,
    ).fetchall():
        d = dict(r)
        vk = d["veh_key"]
        veh_counts[vk] += 1
        if vk not in by_veh:
            by_veh[vk] = d
        ph = d.get("contact_phone")
        if ph:
            phone_counts[ph] += 1
            if ph not in by_phone:
                by_phone[ph] = d

    for item in items:
        vk = item.get("veh_key")
        ph = item.get("target_phone") or item.get("owner_phone") or item.get("driver_phone")
        op = item.get("owner_phone")
        dp = item.get("driver_phone")

        v_hit = by_veh.get(vk)
        p_hit = by_phone.get(ph) or by_phone.get(op) or by_phone.get(dp)

        if v_hit:
            item["campaign_outcome"] = v_hit["outcome"]
            item["campaign_notes"] = v_hit["notes"]
            item["campaign_call_date"] = v_hit["call_date"]
            item["campaign_cre_name"] = v_hit["cre_name"]
            item["campaign_callback_date"] = v_hit["callback_date"]
            item["campaign_verified_jc"] = v_hit["verified_conversion_jc_no"]
            item["campaign_status_scope"] = "vehicle"
            item["campaign_call_count"] = veh_counts[vk]
        elif p_hit:
            item["campaign_outcome"] = p_hit["outcome"]
            item["campaign_notes"] = p_hit["notes"]
            item["campaign_call_date"] = p_hit["call_date"]
            item["campaign_cre_name"] = p_hit["cre_name"]
            item["campaign_callback_date"] = p_hit["callback_date"]
            item["campaign_verified_jc"] = p_hit["verified_conversion_jc_no"]
            item["campaign_status_scope"] = "phone"
            item["campaign_call_count"] = phone_counts.get(p_hit.get("contact_phone"), 1)
        elif vk in sold_vehs:
            item["campaign_outcome"] = "Vehicle Sold"
            item["campaign_notes"] = "Marked sold in previous campaign"
            item["campaign_call_date"] = None
            item["campaign_cre_name"] = None
            item["campaign_callback_date"] = None
            item["campaign_verified_jc"] = None
            item["campaign_status_scope"] = "global_sold"
            item["campaign_call_count"] = 0
        else:
            item["campaign_outcome"] = None
            item["campaign_notes"] = None
            item["campaign_call_date"] = None
            item["campaign_cre_name"] = None
            item["campaign_callback_date"] = None
            item["campaign_verified_jc"] = None
            item["campaign_status_scope"] = None
            item["campaign_call_count"] = 0

    return items


def recalibrate_vehicle_on_odometer(
    conn: sqlite3.Connection,
    veh_key: str,
    actual_odo: float,
    as_of_date: str = SNAPSHOT_DATE,
) -> dict[str, Any]:
    """Immediately recalibrate km/day, PM status, Major Overhaul, and Next FS after CRE logs real odo."""
    row = conn.execute("SELECT * FROM vehicles_master WHERE veh_key = ?", (veh_key,)).fetchone()
    if not row:
        return {}
    v = dict(row)
    platform = v.get("platform") or "LD_DIESEL"
    obd_stage = v.get("obd_stage") or "OBDI"
    unit = v.get("mileage_unit") or "KM"
    model = v.get("model") or ""
    km_per_day = float(v.get("km_per_day") or 120.0)

    # Update km_per_day if we have a prior anchor date & odo
    anchor_dt = v.get("last_6080_visit_dt") or v.get("install_dt")
    anchor_odo = float(v.get("last_odo") or 0.0) if v.get("last_6080_visit_dt") else 0.0
    if unit != "H" and anchor_dt and actual_odo > anchor_odo:
        span = _days_between(anchor_dt, as_of_date)
        if span and span >= 20:
            calc = (actual_odo - anchor_odo) / span
            if 30 <= calc <= 600:
                km_per_day = round(max(40.0, min(500.0, calc)), 1)

    # Recalculate PM cycle & predicted_next_pm_dt
    last_pm_dt = v.get("last_pm_dt") or v.get("last_6080_visit_dt")
    last_pm_odo = v.get("last_pm_odo")
    pm_int_km = get_pm_interval_km(platform, obd_stage, 1 if last_pm_dt else 0)
    expected_pm_days = float(v.get("expected_pm_days") or max(60.0, min(450.0, pm_int_km / km_per_day)))
    if unit != "H":
        expected_pm_days = round(max(60.0, min(450.0, pm_int_km / km_per_day)), 1)

    pm_status = v.get("pm_status") or "Unknown"
    pm_cycle_ratio = v.get("pm_cycle_ratio")
    predicted_next_pm_dt = v.get("predicted_next_pm_dt")

    if unit != "H" and last_pm_odo and last_pm_odo > 0:
        km_since_pm = max(0.0, actual_odo - float(last_pm_odo))
        pm_cycle_ratio = round(km_since_pm / max(1000.0, float(pm_int_km)), 2)
        days_since_last = _days_between(v.get("last_6080_visit_dt"), as_of_date)
        if days_since_last is not None and days_since_last > 730:
            pm_status = "Dormant (>2yr)"
            predicted_next_pm_dt = None
        elif pm_cycle_ratio < 0.75:
            pm_status = "Healthy / Not Due Yet"
            km_rem = (float(last_pm_odo) + pm_int_km) - actual_odo
            predicted_next_pm_dt = _add_days(as_of_date, min(450.0, max(1.0, km_rem / max(40.0, km_per_day))))
        elif pm_cycle_ratio <= 1.15:
            pm_status = "PM Due Window"
            km_rem = max(0.0, (float(last_pm_odo) + pm_int_km) - actual_odo)
            predicted_next_pm_dt = _add_days(as_of_date, min(450.0, km_rem / max(40.0, km_per_day)))
        elif pm_cycle_ratio <= 1.75:
            pm_status = "Overdue / Slipping"
            predicted_next_pm_dt = as_of_date
        else:
            pm_status = "Truly Churned (<2yr)"
            predicted_next_pm_dt = as_of_date

    # Recalculate Major Overhaul proximity
    major_due = v.get("major_overhaul_due") or 0
    if unit != "H":
        major_int_km = get_major_interval_km(platform, obd_stage)
        next_mult = max(major_int_km, round(actual_odo / major_int_km) * major_int_km)
        if abs(actual_odo - next_mult) <= 10000:
            major_due = 1

    # Recalculate Next Free Service stage & date with Highest-Stage + 15k Grace Guard
    next_fs_stage = v.get("next_fs_stage")
    next_fs_target_km = v.get("next_fs_target_km")
    predicted_next_fs_dt = v.get("predicted_next_fs_dt")
    if next_fs_stage:
        fs_targets = get_fs_targets(platform, obd_stage, model)
        try:
            cur_idx = int(next_fs_stage.split("-")[1]) - 1
        except Exception:
            cur_idx = 0
        new_stage = None
        new_target = None
        new_fs_dt = None
        for s_idx in range(max(0, cur_idx), len(fs_targets)):
            tgt = float(fs_targets[s_idx])
            if actual_odo > tgt + 15000.0:
                continue
            new_stage = f"FS-{s_idx + 1}"
            new_target = tgt
            km_rem = max(0.0, tgt - actual_odo)
            new_fs_dt = _add_days(as_of_date, min(365.0, km_rem / max(40.0, km_per_day)))
            break
        next_fs_stage, next_fs_target_km, predicted_next_fs_dt = new_stage, new_target, new_fs_dt

    conn.execute(
        """
        UPDATE vehicles_master
        SET last_odo = ?, projected_odo = ?, km_per_day = ?, expected_pm_days = ?,
            pm_cycle_ratio = ?, pm_status = ?, predicted_next_pm_dt = ?,
            major_overhaul_due = ?, next_fs_stage = ?, next_fs_target_km = ?,
            predicted_next_fs_dt = ?
        WHERE veh_key = ?
        """,
        (
            actual_odo,
            actual_odo,
            km_per_day,
            expected_pm_days,
            pm_cycle_ratio,
            pm_status,
            predicted_next_pm_dt,
            major_due,
            next_fs_stage,
            next_fs_target_km,
            predicted_next_fs_dt,
            veh_key,
        ),
    )

    return {
        "projected_odo": actual_odo,
        "km_per_day": km_per_day,
        "pm_cycle_ratio": pm_cycle_ratio,
        "pm_status": pm_status,
        "predicted_next_pm_dt": predicted_next_pm_dt,
        "next_fs_stage": next_fs_stage,
        "predicted_next_fs_dt": predicted_next_fs_dt,
    }


def get_cre_audit_report(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
    cre_name: str | None = None,
    campaign_id: int | None = None,
    call_type: str = "ALL",
    outcome: str = "ALL",
    search: str = "",
    limit: int = 300,
) -> dict[str, Any]:
    """Build management-grade CRE accountability, Actual vs Attempted progress, anti-laziness flags & audit log."""
    now_ist = get_ist_now()
    today_ist = now_ist.strftime("%Y-%m-%d")
    ist_hour = now_ist.hour

    all_time = (start_date or "").upper() == "ALL" or (end_date or "").upper() == "ALL"
    if all_time:
        s_dt, e_dt = None, None
    else:
        s_dt = (start_date or "").strip() or today_ist
        e_dt = (end_date or "").strip() or today_ist
        if e_dt < s_dt:
            e_dt = s_dt

    # Daily target from active campaign (default 20 connected calls/day per CRE)
    daily_cap = 20
    if campaign_id is not None:
        crow = conn.execute("SELECT daily_cap FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        if crow and crow["daily_cap"]:
            daily_cap = int(crow["daily_cap"])
    else:
        crow = conn.execute("SELECT daily_cap FROM campaigns WHERE status='active' ORDER BY id DESC LIMIT 1").fetchone()
        if crow and crow["daily_cap"]:
            daily_cap = int(crow["daily_cap"])

    is_single_today = bool(s_dt and e_dt and s_dt == today_ist and e_dt == today_ist)
    if s_dt and e_dt:
        days_in_range = max(1, min(31, ((_parse_dt(e_dt) - _parse_dt(s_dt)).days + 1) if (_parse_dt(s_dt) and _parse_dt(e_dt)) else 1))
    else:
        days_in_range = 1
    period_target_per_cre = daily_cap * days_in_range

    where = ["1=1"]
    params: list[Any] = []
    if s_dt:
        where.append("o.call_date >= ?")
        params.append(s_dt)
    if e_dt:
        where.append("o.call_date <= ?")
        params.append(e_dt)
    if campaign_id is not None:
        where.append("o.campaign_id = ?")
        params.append(campaign_id)

    raw_rows = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT o.*, v.reg_no, v.customer_name, v.model, v.owner_phone, v.driver_phone,
                   c.name AS campaign_name
            FROM cre_outreach_log o
            LEFT JOIN vehicles_master v ON o.veh_key = v.veh_key
            LEFT JOIN campaigns c ON o.campaign_id = c.id
            WHERE {' AND '.join(where)}
            ORDER BY o.call_date ASC, o.created_at ASC, o.id ASC
            """,
            params,
        ).fetchall()
    ]

    # Overdue callbacks per CRE across latest status per vehicle (within campaign scope if provided)
    cb_params: list[Any] = []
    cb_where = "WHERE campaign_id = ?" if campaign_id is not None else ""
    if campaign_id is not None:
        cb_params.append(campaign_id)
    latest_veh_map: dict[str, dict[str, Any]] = {}
    for cr in conn.execute(
        f"SELECT veh_key, cre_name, outcome, callback_date FROM cre_outreach_log {cb_where} ORDER BY call_date DESC, id DESC",
        cb_params,
    ).fetchall():
        vk = cr["veh_key"]
        if vk not in latest_veh_map:
            latest_veh_map[vk] = dict(cr)

    overdue_cb_by_cre: dict[str, int] = defaultdict(int)
    for vk, info in latest_veh_map.items():
        if info["outcome"] == "Callback Scheduled" and info.get("callback_date") and info["callback_date"] < today_ist:
            overdue_cb_by_cre[normalize_cre_name(info["cre_name"])] += 1

    # Seed scorecard with active CRE users so zero-call CREs are visible immediately
    scorecards: dict[str, dict[str, Any]] = {}

    def _ensure_cre(label: str) -> dict[str, Any]:
        clean = normalize_cre_name(label)
        key = clean.lower()
        if key not in scorecards:
            scorecards[key] = {
                "cre_name": clean,
                "attempted_calls": 0,
                "connected_calls": 0,
                "unconnected_calls": 0,
                "not_reachable_count": 0,
                "wrong_number_count": 0,
                "whatsapp_sent": 0,
                "booked": 0,
                "service_done_6080": 0,
                "callbacks_scheduled": 0,
                "servicing_elsewhere": 0,
                "vehicle_sold": 0,
                "verified_conversions": 0,
                "recovered_revenue_inr": 0.0,
                "missing_notes_connected": 0,
                "rapid_burst_count": 0,
                "longest_idle_gap_min": 0,
                "first_call_ist": None,
                "last_call_ist": None,
                "overdue_callbacks": overdue_cb_by_cre.get(clean, 0),
                "_first_dt": None,
                "_last_dt": None,
            }
        return scorecards[key]

    for ur in conn.execute("SELECT display_name FROM users WHERE role = 'cre' AND is_active = 1").fetchall():
        _ensure_cre(ur["display_name"])

    # Hourly rhythm buckets (09:00 .. 20:00 IST)
    hourly_map: dict[int, dict[str, Any]] = {
        h: {
            "hour": h,
            "label": f"{h if h <= 12 else h - 12}{'AM' if h < 12 else 'PM'}",
            "connected": 0,
            "attempted_only": 0,
            "whatsapp": 0,
        }
        for h in range(9, 21)
    }

    last_phone_dt_by_cre_day: dict[tuple[str, str], datetime] = {}
    annotated_logs: list[dict[str, Any]] = []

    cre_filter_norm = normalize_cre_name(cre_name).lower() if (cre_name and cre_name.upper() != "ALL") else None

    for r in raw_rows:
        out = (r.get("outcome") or "").strip()
        ctype = classify_outreach_outcome(out)
        ist_dt = _utc_str_to_ist_dt(r.get("created_at"))
        c_label = normalize_cre_name(r.get("cre_name"))
        r["cre_name"] = c_label
        c_key = c_label.lower()
        c_date = r.get("call_date") or today_ist

        r["call_type"] = ctype
        r["logged_at_ist"] = ist_dt.strftime("%d %b • %I:%M %p") if ist_dt else c_date
        r["ist_hour"] = ist_dt.hour if ist_dt else None
        r["gap_sec_from_prev"] = None
        r["is_rapid_burst"] = False

        sc = _ensure_cre(c_label)
        if overdue_cb_by_cre.get(c_label, 0) > sc["overdue_callbacks"]:
            sc["overdue_callbacks"] = overdue_cb_by_cre[c_label]

        if not cre_filter_norm or c_key == cre_filter_norm:
            if ist_dt:
                hh = max(9, min(20, ist_dt.hour))
                hourly_map[hh][ctype] += 1

        if ctype == "whatsapp":
            sc["whatsapp_sent"] += 1
        else:
            sc["attempted_calls"] += 1
            if ist_dt:
                if sc["_first_dt"] is None or ist_dt < sc["_first_dt"]:
                    sc["_first_dt"] = ist_dt
                    sc["first_call_ist"] = ist_dt.strftime("%I:%M %p")
                if sc["_last_dt"] is None or ist_dt > sc["_last_dt"]:
                    sc["_last_dt"] = ist_dt
                    sc["last_call_ist"] = ist_dt.strftime("%I:%M %p")

                prev_dt = last_phone_dt_by_cre_day.get((c_key, c_date))
                if prev_dt is not None:
                    gap_sec = int((ist_dt - prev_dt).total_seconds())
                    if gap_sec >= 0:
                        r["gap_sec_from_prev"] = gap_sec
                        if gap_sec < 20:
                            r["is_rapid_burst"] = True
                            sc["rapid_burst_count"] += 1
                        gap_min = round(gap_sec / 60)
                        if gap_min > sc["longest_idle_gap_min"]:
                            sc["longest_idle_gap_min"] = gap_min
                last_phone_dt_by_cre_day[(c_key, c_date)] = ist_dt

            if ctype == "attempted_only":
                sc["unconnected_calls"] += 1
                if out == "Not Reachable":
                    sc["not_reachable_count"] += 1
                elif out == "Wrong Number":
                    sc["wrong_number_count"] += 1
            else:
                sc["connected_calls"] += 1
                if len((r.get("notes") or "").strip()) < 4:
                    sc["missing_notes_connected"] += 1

            if out == "Booked":
                sc["booked"] += 1
            elif out == "Service Done - 6080":
                sc["service_done_6080"] += 1
            elif out == "Callback Scheduled":
                sc["callbacks_scheduled"] += 1
            elif out.startswith("Servicing Elsewhere"):
                sc["servicing_elsewhere"] += 1
            elif out == "Vehicle Sold":
                sc["vehicle_sold"] += 1

            if r.get("verified_conversion_jc_no"):
                sc["verified_conversions"] += 1
                sc["recovered_revenue_inr"] += float(r.get("recovered_revenue_inr") or 0.0)

        annotated_logs.append(r)

    cre_list: list[dict[str, Any]] = []
    for sc in scorecards.values():
        att = sc["attempted_calls"]
        conn_c = sc["connected_calls"]
        unc = sc["unconnected_calls"]
        pos = sc["booked"] + sc["service_done_6080"]

        sc["connect_rate_pct"] = round(100.0 * conn_c / att, 1) if att > 0 else 0.0
        sc["conversion_rate_pct"] = round(100.0 * pos / conn_c, 1) if conn_c > 0 else 0.0
        sc["missing_notes_pct"] = round(100.0 * sc["missing_notes_connected"] / conn_c, 1) if conn_c > 0 else 0.0
        sc["daily_target"] = period_target_per_cre
        sc["target_pct"] = round(100.0 * conn_c / max(1, period_target_per_cre), 1)
        sc["recovered_revenue_inr"] = round(sc["recovered_revenue_inr"], 2)

        flags: list[str] = []
        severity = 0
        if sc["rapid_burst_count"] >= 3:
            flags.append(f"Rapid-click logging ({sc['rapid_burst_count']}x <20s)")
            severity = max(severity, 2)
        if att >= 5 and (unc / att) > 0.60:
            flags.append(f"High unreachable ({round(100 * unc / att)}%)")
            severity = max(severity, 1)
        if sc["longest_idle_gap_min"] >= 90:
            flags.append(f"Long idle gap ({sc['longest_idle_gap_min']}m)")
            severity = max(severity, 1)
        if conn_c >= 4 and sc["missing_notes_pct"] > 50:
            flags.append(f"Missing remarks ({round(sc['missing_notes_pct'])}%)")
            severity = max(severity, 1)
        if sc["overdue_callbacks"] > 0:
            flags.append(f"{sc['overdue_callbacks']} overdue callback(s)")
            severity = max(severity, 1)
        if is_single_today and ist_hour >= 12 and conn_c == 0:
            flags.append("Zero actual calls today")
            severity = max(severity, 2)
        elif is_single_today and ist_hour >= 16 and sc["target_pct"] < 50:
            flags.append(f"Below 50% target ({round(sc['target_pct'])}%)")
            severity = max(severity, 2)

        sc["flags"] = flags
        sc["status"] = "red_flag" if severity == 2 else ("watch" if severity == 1 else "on_track")
        sc.pop("_first_dt", None)
        sc.pop("_last_dt", None)
        cre_list.append(sc)

    cre_list.sort(key=lambda x: (x["connected_calls"], x["booked"] + x["service_done_6080"], x["attempted_calls"]), reverse=True)

    s_q = (search or "").strip().lower()
    filtered_logs: list[dict[str, Any]] = []
    for r in reversed(annotated_logs):
        if cre_filter_norm and (r.get("cre_name") or "").lower() != cre_filter_norm:
            continue
        if call_type and call_type.upper() != "ALL" and r["call_type"] != call_type:
            continue
        if outcome and outcome.upper() != "ALL" and (r.get("outcome") or "") != outcome:
            continue
        if s_q:
            hay = " ".join(str(r.get(k) or "") for k in ("reg_no", "chassis_no", "customer_name", "contact_phone", "notes", "cre_name", "outcome")).lower()
            if s_q not in hay:
                continue
        filtered_logs.append(r)

    sum_cres = [c for c in cre_list if not cre_filter_norm or c["cre_name"].lower() == cre_filter_norm]
    t_att = sum(c["attempted_calls"] for c in sum_cres)
    t_conn = sum(c["connected_calls"] for c in sum_cres)
    t_unc = sum(c["unconnected_calls"] for c in sum_cres)
    t_wa = sum(c["whatsapp_sent"] for c in sum_cres)
    t_bk = sum(c["booked"] for c in sum_cres)
    t_sd = sum(c["service_done_6080"] for c in sum_cres)
    t_cb = sum(c["callbacks_scheduled"] for c in sum_cres)
    t_target = sum(c["daily_target"] for c in sum_cres) or period_target_per_cre

    return {
        "start_date": s_dt or "ALL",
        "end_date": e_dt or "ALL",
        "today_ist": today_ist,
        "campaign_id": campaign_id,
        "daily_cap_per_cre": daily_cap,
        "days_in_range": days_in_range,
        "summary": {
            "attempted_calls": t_att,
            "connected_calls": t_conn,
            "unconnected_calls": t_unc,
            "whatsapp_sent": t_wa,
            "booked": t_bk,
            "service_done_6080": t_sd,
            "callbacks_scheduled": t_cb,
            "connect_rate_pct": round(100.0 * t_conn / t_att, 1) if t_att > 0 else 0.0,
            "conversion_rate_pct": round(100.0 * (t_bk + t_sd) / t_conn, 1) if t_conn > 0 else 0.0,
            "daily_target": t_target,
            "target_pct": round(100.0 * t_conn / max(1, t_target), 1),
            "active_cres": len([c for c in cre_list if c["attempted_calls"] > 0]),
            "red_flag_cres": len([c for c in cre_list if c["status"] == "red_flag"]),
            "total_logs_matching": len(filtered_logs),
        },
        "cre_scorecards": cre_list,
        "hourly": [hourly_map[h] for h in range(9, 21)],
        "items": filtered_logs[:limit],
    }
