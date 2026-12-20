"""Adaptive learning, call-hygiene cooldowns, due callbacks, and live odometer recalibration."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
import math
import sqlite3
from typing import Any

from backend.config import SNAPSHOT_DATE
from backend.schedules import (
    PLATFORM_SPECS,
    get_fs_targets,
    get_major_interval_km,
    get_pm_interval_km,
)
from backend.whatsapp import get_ist_today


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
        if out == "WhatsApp Sent":
            continue
        b = r["bucket"] or "P3"
        if b not in b_stats:
            b_stats[b] = {"calls": 0, "reached": 0, "successes": 0, "booked": 0, "verified": 0, "revenue": 0.0}
        st = b_stats[b]
        st["calls"] += 1
        is_booked = out == "Booked"
        is_verified = bool(r["verified_conversion_jc_no"])
        is_reached = out not in ("Not Reachable", "Wrong Number")
        if is_reached:
            st["reached"] += 1
        if is_booked:
            st["booked"] += 1
        if is_verified:
            st["verified"] += 1
            st["revenue"] += float(r["recovered_revenue_inr"] or 0.0)
        if is_booked or is_verified:
            st["successes"] += 1

        if out.startswith("Servicing Elsewhere"):
            lbl = (r["competitor_name"] or out).strip()
            objections[lbl] += 1

        cre = r["cre_name"] or "Unknown"
        if cre not in cre_stats:
            cre_stats[cre] = {"cre_name": cre, "calls": 0, "booked": 0, "verified": 0, "revenue": 0.0}
        cre_stats[cre]["calls"] += 1
        if is_booked:
            cre_stats[cre]["booked"] += 1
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
