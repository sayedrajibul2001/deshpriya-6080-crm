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


def compute_adaptive_weights(conn: sqlite3.Connection) -> dict[str, Any]:
    """Compute Beta-Binomial Empirical Bayes conversion adjustments per bucket from real outcomes."""
    prior_alpha = 6.0
    prior_beta = 14.0
    prior_mean = prior_alpha / (prior_alpha + prior_beta)  # 0.30 baseline
    prior_logit = math.log(prior_mean / (1.0 - prior_mean))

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
        b = r["bucket"] or "P3"
        if b not in b_stats:
            b_stats[b] = {"calls": 0, "reached": 0, "successes": 0, "booked": 0, "verified": 0, "revenue": 0.0}
        st = b_stats[b]
        st["calls"] += 1

        out = r["outcome"] or ""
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


def get_due_callbacks(conn: sqlite3.Connection, as_of_date: str = SNAPSHOT_DATE, limit: int = 25) -> list[dict[str, Any]]:
    """Return vehicles whose latest disposition is Callback Scheduled with callback_date <= as_of_date."""
    rows = conn.execute(
        """
        SELECT v.veh_key, v.chassis_no, v.reg_no, v.customer_name, v.model, v.priority_bucket,
               v.owner_phone, v.driver_phone, v.est_ticket_inr, v.last_call_date, v.last_callback_date,
               v.action_reason
        FROM vehicles_master v
        WHERE v.is_vecv_oem = 0 AND v.is_b2b_quarantined = 0
          AND v.last_disposition = 'Callback Scheduled'
          AND v.last_callback_date IS NOT NULL
          AND v.last_callback_date <= ?
          AND (v.owner_phone IS NOT NULL OR v.driver_phone IS NOT NULL)
        ORDER BY v.last_callback_date ASC, v.est_ticket_inr DESC
        LIMIT ?
        """,
        (as_of_date, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def get_cooldown_suppressed_vehicles(conn: sqlite3.Connection, as_of_date: str = SNAPSHOT_DATE) -> dict[str, str]:
    """Return veh_key -> suppression reason based on call-fatigue & outcome cooldown rules."""
    suppressed: dict[str, str] = {}
    logs_by_veh: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for r in conn.execute(
        """
        SELECT o.veh_key, o.call_date, o.outcome, o.callback_date, v.owner_phone, v.driver_phone
        FROM cre_outreach_log o
        JOIN vehicles_master v ON o.veh_key = v.veh_key
        ORDER BY o.call_date DESC, o.id DESC
        """
    ).fetchall():
        logs_by_veh[r["veh_key"]].append(dict(r))

    for vk, logs in logs_by_veh.items():
        latest = logs[0]
        out = latest["outcome"]
        cdate = latest["call_date"]
        age = _days_between(cdate, as_of_date)
        age = age if age is not None else 999

        if out == "Vehicle Sold":
            suppressed[vk] = "Vehicle Sold"
        elif out == "Booked" and age <= 30:
            suppressed[vk] = f"Already Booked ({cdate})"
        elif out == "Callback Scheduled" and latest.get("callback_date") and latest["callback_date"] > as_of_date:
            suppressed[vk] = f"Scheduled for {latest['callback_date']}"
        elif out.startswith("Servicing Elsewhere") and age <= 45:
            suppressed[vk] = f"Competitor cooldown ({age}d ago)"
        elif out == "Wrong Number" and not latest.get("owner_phone") and not latest.get("driver_phone"):
            suppressed[vk] = "Wrong Number (no valid phone)"
        elif out == "Not Reachable":
            recent_nr = sum(
                1
                for lg in logs[:4]
                if lg["outcome"] == "Not Reachable" and (_days_between(lg["call_date"], as_of_date) or 999) <= 30
            )
            if age <= 3 or recent_nr >= 3:
                suppressed[vk] = f"Not Reachable cooldown ({recent_nr}x)"

    return suppressed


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
