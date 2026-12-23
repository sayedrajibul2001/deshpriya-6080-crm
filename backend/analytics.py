"""Analytics engines: Predictable Next FS, PM Workbench, Best ROI, Campaign Optimizer, Store Forecast."""
from __future__ import annotations

from datetime import datetime, timedelta
import math
import sqlite3
from typing import Any

from backend.adaptive import (
    compute_adaptive_weights,
    enrich_with_campaign_status,
    get_cooldown_suppressed_vehicles,
    get_due_callbacks,
)
from backend.config import SNAPSHOT_DATE
from backend.schedules import get_oem_lubricant_quote
from backend.whatsapp import get_ist_today


def _parse_date(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d")
    except ValueError:
        return None


def _date_diff(d1: str | None, d2: str | None) -> int | None:
    dt1, dt2 = _parse_date(d1), _parse_date(d2)
    if not dt1 or not dt2:
        return None
    return (dt2 - dt1).days


def _add_days(d: str, days: int) -> str:
    dt = datetime.strptime(d[:10], "%Y-%m-%d") + timedelta(days=days)
    return dt.strftime("%Y-%m-%d")


def get_predictable_next_fs(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
    stage: str | None = None,
    region: str | None = None,
    dealer_filter: str | None = None,
    search: str | None = None,
    limit: int = 200,
    campaign_id: int | None = None,
) -> dict[str, Any]:
    """Return Predictable Next Free Service vehicles with date range and stage breakdown."""
    where = [
        "is_vecv_oem = 0",
        "is_b2b_quarantined = 0",
        "next_fs_stage IS NOT NULL",
        "predicted_next_fs_dt IS NOT NULL",
    ]
    params: list[Any] = []
    if start_date:
        where.append("predicted_next_fs_dt >= ?")
        params.append(start_date)
    if end_date:
        where.append("predicted_next_fs_dt <= ?")
        params.append(end_date)
    if stage and stage.upper() != "ALL":
        where.append("next_fs_stage = ?")
        params.append(stage.upper())
    if region == "local":
        where.append("is_local_medinipur = 1")
    elif region == "corridor":
        where.append("days_25km_1y > 0")
    if dealer_filter == "non_6080":
        where.append("is_6080_vehicle = 0")
    elif dealer_filter == "6080":
        where.append("is_6080_vehicle = 1")
    if search:
        like = f"%{search.strip()}%"
        where.append("(chassis_no LIKE ? OR reg_no LIKE ? OR customer_name LIKE ? OR owner_phone LIKE ?)")
        params.extend([like, like, like, like])

    sql = f"""
        SELECT * FROM vehicles_master
        WHERE {' AND '.join(where)}
        ORDER BY predicted_next_fs_dt ASC, days_25km_1y DESC, is_local_medinipur DESC
        LIMIT ?
    """
    rows = [dict(r) for r in conn.execute(sql, [*params, limit]).fetchall()]

    # Summary KPIs across full FS pool (respecting non-date hygiene)
    all_fs = conn.execute(
        """
        SELECT next_fs_stage, predicted_next_fs_dt, is_local_medinipur, is_6080_vehicle, projected_odo, next_fs_target_km
        FROM vehicles_master
        WHERE is_vecv_oem=0 AND is_b2b_quarantined=0 AND next_fs_stage IS NOT NULL AND predicted_next_fs_dt IS NOT NULL
        """
    ).fetchall()

    summary = {
        "total_pool": len(all_fs),
        "ready_now_or_7d": 0,
        "due_15d": 0,
        "due_30d": 0,
        "local_medinipur": 0,
        "non_6080_conquest": 0,
        "by_stage": {"FS-1": 0, "FS-2": 0, "FS-3": 0},
    }
    for r in all_fs:
        st = r["next_fs_stage"]
        if st in summary["by_stage"]:
            summary["by_stage"][st] += 1
        if r["is_local_medinipur"]:
            summary["local_medinipur"] += 1
        if not r["is_6080_vehicle"]:
            summary["non_6080_conquest"] += 1
        dd = _date_diff(SNAPSHOT_DATE, r["predicted_next_fs_dt"])
        if dd is not None:
            if dd <= 7:
                summary["ready_now_or_7d"] += 1
            if dd <= 15:
                summary["due_15d"] += 1
            if dd <= 30:
                summary["due_30d"] += 1

    for r in rows:
        cur_odo = r.get("projected_odo") or 0
        tgt = r.get("next_fs_target_km") or 0
        r["km_remaining"] = max(0, round(tgt - cur_odo))
        dd = _date_diff(SNAPSHOT_DATE, r.get("predicted_next_fs_dt"))
        r["days_to_fs"] = dd
        r["fs_urgency"] = "Ready / Overdue" if (dd is not None and dd <= 0) else ("Imminent (<=15d)" if (dd is not None and dd <= 15) else "Upcoming")

    enrich_with_campaign_status(conn, rows, campaign_id=campaign_id)
    return {"summary": summary, "count": len(rows), "items": rows}


def get_pm_vehicles(
    conn: sqlite3.Connection,
    view_tab: str = "pm_due",
    segment: str | None = None,
    fuel: str | None = None,
    search: str | None = None,
    limit: int = 200,
    campaign_id: int | None = None,
) -> dict[str, Any]:
    """Return Preventive Maintenance workbench lists and counts."""
    base_where = ["is_vecv_oem = 0", "is_b2b_quarantined = 0", "is_6080_vehicle = 1"]
    tab_clauses = {
        "pm_due": "pm_status = 'PM Due Window' AND next_fs_stage IS NULL",
        "overdue": "pm_status = 'Overdue / Slipping' AND next_fs_stage IS NULL",
        "major_overhaul": "major_overhaul_due = 1 AND next_fs_stage IS NULL",
        "engine_hours": "mileage_unit = 'H'",
        "churned": "pm_status = 'Truly Churned (<2yr)'",
        "warranty_cliff": "warranty_cliff_days IS NOT NULL",
        "all": "((pm_status IN ('PM Due Window', 'Overdue / Slipping') OR major_overhaul_due = 1) AND next_fs_stage IS NULL) OR pm_status = 'Truly Churned (<2yr)'",
    }
    where = list(base_where)
    where.append(tab_clauses.get(view_tab, tab_clauses["pm_due"]))
    params: list[Any] = []
    if segment and segment.upper() != "ALL":
        where.append("segment = ?")
        params.append(segment.upper())
    if fuel and fuel.upper() != "ALL":
        where.append("fuel_type = ?")
        params.append(fuel.upper())
    if search:
        like = f"%{search.strip()}%"
        where.append("(chassis_no LIKE ? OR reg_no LIKE ? OR customer_name LIKE ? OR owner_phone LIKE ?)")
        params.extend([like, like, like, like])

    sql = f"""
        SELECT v.*, i.repeat_aggregate, i.breakdowns_all, i.last_jc_dt
        FROM vehicles_master v
        LEFT JOIN vehicle_item_intel i ON v.chassis_no = i.chassis_no
        WHERE {' AND '.join(where)}
        ORDER BY v.major_overhaul_due DESC, COALESCE(v.pm_cycle_ratio, 0) DESC, v.ltv_6080_inr DESC
        LIMIT ?
    """
    rows = [dict(r) for r in conn.execute(sql, [*params, limit]).fetchall()]
    for r in rows:
        r["oem_quote_items"] = get_oem_lubricant_quote(r.get("platform") or "LD_DIESEL", bool(r.get("is_cng_ev_bus")))

    counts_row = conn.execute(
        """
        SELECT
            SUM(CASE WHEN pm_status='PM Due Window' AND next_fs_stage IS NULL THEN 1 ELSE 0 END) AS pm_due,
            SUM(CASE WHEN pm_status='Overdue / Slipping' AND next_fs_stage IS NULL THEN 1 ELSE 0 END) AS overdue,
            SUM(CASE WHEN major_overhaul_due=1 AND next_fs_stage IS NULL THEN 1 ELSE 0 END) AS major_overhaul,
            SUM(CASE WHEN mileage_unit='H' THEN 1 ELSE 0 END) AS engine_hours,
            SUM(CASE WHEN pm_status='Truly Churned (<2yr)' THEN 1 ELSE 0 END) AS churned,
            SUM(CASE WHEN warranty_cliff_days IS NOT NULL THEN 1 ELSE 0 END) AS warranty_cliff
        FROM vehicles_master
        WHERE is_vecv_oem=0 AND is_b2b_quarantined=0 AND is_6080_vehicle=1
        """
    ).fetchone()

    enrich_with_campaign_status(conn, rows, campaign_id=campaign_id)
    return {
        "counts": dict(counts_row) if counts_row else {},
        "count": len(rows),
        "items": rows,
    }


def _score_roi_and_prob(
    row: dict[str, Any],
    start_date: str,
    end_date: str,
    campaign_mode: bool = False,
    adaptive_delta: float = 0.0,
    is_due_callback: bool = False,
) -> tuple[float, float, float, str]:
    """Compute calibrated logistic (conversion_prob, est_ticket_inr, expected_roi_inr, trigger_tag)."""
    ticket = float(row.get("est_ticket_inr") or 12000.0)
    bucket = row.get("priority_bucket") or "P5"
    days_25 = int(row.get("days_25km_1y") or 0)
    is_6080 = bool(row.get("is_6080_vehicle"))
    has_owner = bool(row.get("owner_phone"))
    pm_status = row.get("pm_status") or ""
    pm_ratio = row.get("pm_cycle_ratio")
    major_due = bool(row.get("major_overhaul_due"))
    leakage = bool(row.get("is_parts_only_leakage"))
    ghost = bool(row.get("is_active_ghost"))
    defector = bool(row.get("is_6081_defector"))
    wty_days = row.get("warranty_cliff_days")
    next_pm = row.get("predicted_next_pm_dt")
    next_fs = row.get("predicted_next_fs_dt")
    days_since = row.get("days_since_last_visit")
    days_since_pm = _date_diff(row.get("last_pm_dt"), SNAPSHOT_DATE)

    walkaway_dt = row.get("last_t0_walkaway_dt")
    last_6080_dt = row.get("last_6080_visit_dt")
    walkaway_age = _date_diff(walkaway_dt, SNAPSHOT_DATE) if walkaway_dt else None
    is_fresh_walkaway = bool(
        row.get("is_unbilled_walkaway_2026")
        and walkaway_age is not None
        and walkaway_age <= 45
        and (not last_6080_dt or walkaway_dt >= last_6080_dt)
    )

    is_chronic_pm_skipper = bool(
        (pm_ratio is not None and pm_ratio > 1.75)
        or (days_since_pm is not None and days_since_pm > 540)
        or pm_status in ("Truly Churned (<2yr)", "Dormant (>2yr)")
    )

    fs_cutoff = _add_days(end_date, 14)
    has_imminent_fs = bool(row.get("next_fs_stage") and next_fs and next_fs <= fs_cutoff)

    logit = -2.10
    triggers: list[str] = []

    # 1. Fresh, actionable conversion triggers
    if is_due_callback:
        logit += 1.20
        triggers.append("Due Callback Today")

    srm_st = row.get("srm_lead_status") or ""
    srm_booked_no_show = bool(row.get("srm_booking_taken") == 1 and row.get("srm_converted") != 1)
    srm_open = bool(srm_st not in ("", "No Service", "SYSTEM REMOVED", "Booking Confirmed") and row.get("srm_converted") != 1)
    if srm_booked_no_show:
        logit += 0.95
        triggers.append("SRM Booked No-Show")
    elif srm_open:
        logit += 0.50
        triggers.append(f"SRM Lead ({srm_st})")

    if is_fresh_walkaway:
        logit += 1.15
        triggers.append("Recent Unbilled T0 Walk-Away")

    if has_imminent_fs:
        logit += 1.05
        triggers.append(f"{row['next_fs_stage']} Due ({next_fs})")

    if pm_ratio is not None and 0.75 <= pm_ratio <= 1.20 and not is_chronic_pm_skipper:
        logit += 0.95
        triggers.append(f"On-Time PM Due (ratio {pm_ratio})")
    elif pm_ratio is not None and 1.20 < pm_ratio <= 1.55 and not is_chronic_pm_skipper:
        logit += 0.60
        triggers.append(f"Fresh PM Overdue (ratio {pm_ratio})")
    elif next_pm and start_date <= next_pm <= end_date and not is_chronic_pm_skipper:
        logit += 0.65
        triggers.append(f"PM Due by {next_pm}")

    if leakage:
        logit += 0.75
        triggers.append("Active OTC Parts Buyer")

    if wty_days is not None and wty_days <= 45:
        logit += 0.55
        triggers.append(f"Warranty Cliff ({wty_days}d)")

    if major_due and not is_chronic_pm_skipper:
        logit += 0.25
        triggers.append("Major Overhaul")

    # 2. Proximity & Local Presence
    if days_25 >= 30:
        logit += 0.75 if campaign_mode else 0.55
        triggers.append(f"Weekly Corridor ({days_25}d/yr)")
    elif days_25 >= 15:
        logit += 0.50 if campaign_mode else 0.35
        triggers.append(f"Frequent 25km ({days_25}d/yr)")
    elif days_25 >= 5:
        logit += 0.25 if campaign_mode else 0.15
        triggers.append(f"25km Active ({days_25}d/yr)")
    elif row.get("is_local_medinipur"):
        logit += 0.35
        triggers.append("Local Medinipur")

    # 3. 6080 Affinity & Reachability
    if is_6080 and (days_since is None or days_since <= 240):
        logit += 0.45 if (row.get("visits_6080") or 0) >= 3 else 0.25
    if has_owner:
        logit += 0.30
    else:
        logit -= 0.35

    # 4. Penalties (deprioritize chronic PM skippers, just-serviced, & long-silent vehicles)
    if is_chronic_pm_skipper:
        logit -= 1.15 if campaign_mode else 0.45
    if days_since is not None and days_since < 21 and not is_fresh_walkaway and not has_imminent_fs and not leakage:
        logit -= 1.25
    if days_since is not None and days_since > 365 and days_25 == 0:
        logit -= 0.95
    if defector and campaign_mode:
        logit -= 0.25
    if ghost and not is_chronic_pm_skipper:
        triggers.append("Active Ghost")

    if adaptive_delta:
        logit += adaptive_delta

    prob = round(max(0.05, min(0.94, 1.0 / (1.0 + math.exp(-logit)))), 3)
    exp_roi = round(ticket * prob, 0)
    trigger_tag = " • ".join(triggers[:3]) if triggers else (row.get("action_reason") or bucket)
    return prob, round(ticket, 0), exp_roi, trigger_tag


def _bundle_rows_by_owner(rows: list[dict[str, Any]], sort_by: str = "prob") -> list[dict[str, Any]]:
    """Bundle multiple eligible vehicles sharing the same target_phone into 1 CRE call slot."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        ph = r.get("target_phone") or r["veh_key"]
        groups.setdefault(ph, []).append(r)

    bundled: list[dict[str, Any]] = []
    for _, grp in groups.items():
        if sort_by == "roi":
            grp.sort(key=lambda x: (x["expected_roi_inr"], x["conversion_prob"]), reverse=True)
        else:
            grp.sort(key=lambda x: (x["conversion_prob"], x["expected_roi_inr"]), reverse=True)
        lead = dict(grp[0])
        lead["fleet_bundle_count"] = len(grp)
        lead["fleet_bundle_regs"] = ", ".join((g.get("reg_no") or g.get("chassis_no") or "") for g in grp[:5])
        lead["fleet_bundle_est_inr"] = round(sum(float(g.get("est_ticket_inr") or 0) for g in grp))
        lead["fleet_bundle_roi_inr"] = round(sum(float(g.get("expected_roi_inr") or 0) for g in grp))
        if len(grp) >= 2:
            # Multi-truck fleet call synergy (+0.15 logit)
            p = lead["conversion_prob"]
            old_logit = math.log(max(0.01, p) / max(0.01, 1.0 - p))
            new_p = round(max(0.05, min(0.94, 1.0 / (1.0 + math.exp(-(old_logit + 0.15))))), 3)
            lead["conversion_prob"] = new_p
            lead["expected_roi_inr"] = round(lead["est_ticket_inr"] * new_p, 0)
        bundled.append(lead)
    return bundled


def get_best_roi_call_list(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
    buckets: str | None = None,
    exclude_called_days: int = 7,
    limit: int = 100,
    bundle_by_owner: bool = True,
    campaign_id: int | None = None,
) -> dict[str, Any]:
    """Return Best ROI Call List within selectable date range ranked by Expected ROI (INR)."""
    today_ist = get_ist_today()
    s_dt = start_date or today_ist
    e_dt = end_date or _add_days(s_dt, 14)

    adaptive = compute_adaptive_weights(conn, campaign_id=campaign_id)
    due_cb_keys = {r["veh_key"] for r in get_due_callbacks(conn, today_ist, campaign_id=campaign_id, limit=200)}
    if exclude_called_days == 0:
        suppressed = {
            r["veh_key"]: "Vehicle Sold"
            for r in conn.execute("SELECT DISTINCT veh_key FROM cre_outreach_log WHERE outcome = 'Vehicle Sold'").fetchall()
        }
    else:
        suppressed = get_cooldown_suppressed_vehicles(conn, today_ist, campaign_id=campaign_id)
        cutoff_called = _add_days(today_ist, -exclude_called_days)
        if campaign_id is not None:
            recent_rows = conn.execute(
                "SELECT DISTINCT veh_key FROM cre_outreach_log WHERE campaign_id = ? AND call_date >= ? AND outcome != 'WhatsApp Sent'",
                (campaign_id, cutoff_called),
            ).fetchall()
        else:
            recent_rows = conn.execute(
                "SELECT DISTINCT veh_key FROM cre_outreach_log WHERE call_date >= ? AND outcome != 'WhatsApp Sent'",
                (cutoff_called,),
            ).fetchall()
        for rr in recent_rows:
            rvk = rr["veh_key"]
            if rvk not in due_cb_keys and rvk not in suppressed:
                suppressed[rvk] = f"Called within {exclude_called_days}d"

    fs_cutoff = _add_days(e_dt, 14)
    walkaway_cutoff = _add_days(SNAPSHOT_DATE, -30)
    where = [
        "is_vecv_oem = 0",
        "is_b2b_quarantined = 0",
        "priority_bucket IS NOT NULL",
        "(owner_phone IS NOT NULL OR driver_phone IS NOT NULL)",
        "COALESCE(pm_status, '') != 'Dormant (>2yr)'",
        """(
            (COALESCE(pm_status, '') != 'Truly Churned (<2yr)' AND (pm_cycle_ratio IS NULL OR pm_cycle_ratio <= 1.75))
            OR (next_fs_stage IS NOT NULL AND predicted_next_fs_dt <= ?)
            OR is_parts_only_leakage = 1
            OR (is_unbilled_walkaway_2026 = 1 AND last_t0_walkaway_dt >= ? AND (last_6080_visit_dt IS NULL OR last_t0_walkaway_dt >= last_6080_visit_dt))
        )""",
    ]
    params: list[Any] = [fs_cutoff, walkaway_cutoff]
    if buckets and buckets.upper() != "ALL":
        b_list = [b.strip().upper() for b in buckets.split(",") if b.strip()]
        if b_list:
            placeholders = ",".join("?" for _ in b_list)
            where.append(f"priority_bucket IN ({placeholders})")
            params.extend(b_list)

    # Date window filter: include vehicles whose predicted PM/FS/Warranty falls <= e_dt (or active P1/P2/Walkaway)
    where.append(
        """(
            priority_bucket IN ('P1', 'P2')
            OR is_unbilled_walkaway_2026 = 1
            OR major_overhaul_due = 1
            OR (predicted_next_pm_dt IS NOT NULL AND predicted_next_pm_dt <= ?)
            OR (predicted_next_fs_dt IS NOT NULL AND predicted_next_fs_dt <= ?)
            OR (warranty_cliff_dt IS NOT NULL AND warranty_cliff_dt <= ?)
            OR (priority_bucket = 'P5' AND days_25km_1y >= 10)
        )"""
    )
    params.extend([e_dt, e_dt, _add_days(e_dt, 30)])

    rows = [
        dict(r)
        for r in conn.execute(
            f"SELECT * FROM vehicles_master WHERE {' AND '.join(where)}",
            params,
        ).fetchall()
    ]

    scored: list[dict[str, Any]] = []
    for r in rows:
        vk = r["veh_key"]
        if vk in suppressed:
            continue
        b_delta = adaptive["bucket_weights"].get(r.get("priority_bucket") or "", {}).get("delta_logit", 0.0)
        is_cb = vk in due_cb_keys
        prob, ticket, roi, tag = _score_roi_and_prob(
            r, s_dt, e_dt, campaign_mode=False, adaptive_delta=b_delta, is_due_callback=is_cb
        )
        r["conversion_prob"] = prob
        r["est_ticket_inr"] = ticket
        r["expected_roi_inr"] = roi
        r["roi_trigger"] = tag
        r["adaptive_delta_logit"] = b_delta
        r["target_phone"] = r.get("owner_phone") or r.get("driver_phone")
        r["target_role"] = "OWNER" if r.get("owner_phone") else "DRIVER"
        r["fleet_bundle_count"] = 1
        r["fleet_bundle_regs"] = r.get("reg_no") or r.get("chassis_no") or ""
        r["fleet_bundle_est_inr"] = ticket
        r["fleet_bundle_roi_inr"] = roi
        scored.append(r)

    if bundle_by_owner:
        scored = _bundle_rows_by_owner(scored, sort_by="roi")

    scored.sort(key=lambda x: (x.get("fleet_bundle_roi_inr", x["expected_roi_inr"]), x["conversion_prob"], x["ltv_6080_inr"] or 0), reverse=True)
    top = scored[:limit]
    enrich_with_campaign_status(conn, top, campaign_id=campaign_id)

    return {
        "start_date": s_dt,
        "end_date": e_dt,
        "campaign_id": campaign_id,
        "bundle_by_owner": bundle_by_owner,
        "suppressed_cooldown_count": len(suppressed),
        "total_eligible": len(scored),
        "returned": len(top),
        "total_expected_roi_inr": round(sum(x.get("fleet_bundle_roi_inr", x["expected_roi_inr"]) for x in top)),
        "total_est_ticket_inr": round(sum(x.get("fleet_bundle_est_inr", x["est_ticket_inr"]) for x in top)),
        "avg_conversion_prob": round(sum(x["conversion_prob"] for x in top) / max(1, len(top)), 3),
        "items": top,
    }


def get_campaign_conversion_optimizer(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
    daily_cap: int = 20,
    focus: str = "balanced",
    include_sundays: bool = True,
    bundle_by_owner: bool = True,
    campaign_id: int | None = None,
) -> dict[str, Any]:
    """Optimize a day-by-day call plan to maximize conversions before target campaign cutoff date."""
    today_ist = get_ist_today()
    s_dt = start_date or today_ist
    e_dt = end_date or _add_days(s_dt, 7)
    d1 = _parse_date(s_dt) or datetime.strptime(today_ist, "%Y-%m-%d")
    d2 = _parse_date(e_dt) or (d1 + timedelta(days=7))
    if d2 < d1:
        d2 = d1

    adaptive = compute_adaptive_weights(conn, campaign_id=campaign_id)
    suppressed = get_cooldown_suppressed_vehicles(conn, today_ist, campaign_id=campaign_id)
    due_cb_keys = {r["veh_key"] for r in get_due_callbacks(conn, today_ist, campaign_id=campaign_id, limit=200)}

    campaign_days: list[str] = []
    cur = d1
    while cur <= d2 and len(campaign_days) < 60:
        if include_sundays or cur.weekday() != 6:
            campaign_days.append(cur.strftime("%Y-%m-%d"))
        cur += timedelta(days=1)
    if not campaign_days:
        campaign_days = [d1.strftime("%Y-%m-%d")]

    total_slots = len(campaign_days) * max(1, min(200, daily_cap))

    fs_cutoff = _add_days(e_dt, 14)
    walkaway_cutoff = _add_days(SNAPSHOT_DATE, -30)
    where = [
        "is_vecv_oem = 0",
        "is_b2b_quarantined = 0",
        "priority_bucket IS NOT NULL",
        "(owner_phone IS NOT NULL OR driver_phone IS NOT NULL)",
        "COALESCE(pm_status, '') != 'Dormant (>2yr)'",
        """(
            (COALESCE(pm_status, '') != 'Truly Churned (<2yr)' AND (pm_cycle_ratio IS NULL OR pm_cycle_ratio <= 1.75))
            OR (next_fs_stage IS NOT NULL AND predicted_next_fs_dt <= ?)
            OR is_parts_only_leakage = 1
            OR (is_unbilled_walkaway_2026 = 1 AND last_t0_walkaway_dt >= ? AND (last_6080_visit_dt IS NULL OR last_t0_walkaway_dt >= last_6080_visit_dt))
        )""",
    ]
    params: list[Any] = [fs_cutoff, walkaway_cutoff]
    if focus == "retention":
        where.append("priority_bucket IN ('P1', 'P2', 'P3')")
    elif focus == "fs_conquest":
        where.append("priority_bucket IN ('P4', 'P5')")
    elif focus == "pm_major":
        where.append("is_6080_vehicle = 1")
        where.append("next_fs_stage IS NULL")
        where.append("COALESCE(priority_bucket, '') != 'P4'")
        where.append("(pm_status IN ('PM Due Window', 'Overdue / Slipping') OR major_overhaul_due = 1)")

    rows = [
        dict(r)
        for r in conn.execute(
            f"SELECT * FROM vehicles_master WHERE {' AND '.join(where)}",
            params,
        ).fetchall()
    ]

    scored: list[dict[str, Any]] = []
    for r in rows:
        vk = r["veh_key"]
        if vk in suppressed:
            continue
        b_delta = adaptive["bucket_weights"].get(r.get("priority_bucket") or "", {}).get("delta_logit", 0.0)
        is_cb = vk in due_cb_keys
        prob, ticket, roi, tag = _score_roi_and_prob(
            r, s_dt, e_dt, campaign_mode=True, adaptive_delta=b_delta, is_due_callback=is_cb
        )
        r["conversion_prob"] = prob
        r["est_ticket_inr"] = ticket
        r["expected_roi_inr"] = roi
        r["optimizer_reason"] = tag
        r["adaptive_delta_logit"] = b_delta
        r["target_phone"] = r.get("owner_phone") or r.get("driver_phone")
        r["target_role"] = "OWNER" if r.get("owner_phone") else "DRIVER"
        r["fleet_bundle_count"] = 1
        r["fleet_bundle_regs"] = r.get("reg_no") or r.get("chassis_no") or ""
        r["fleet_bundle_est_inr"] = ticket
        r["fleet_bundle_roi_inr"] = roi
        scored.append(r)

    if bundle_by_owner:
        scored = _bundle_rows_by_owner(scored, sort_by="prob")

    # Sort primarily by conversion probability (then bundled ROI) to maximize conversions by e_dt
    scored.sort(key=lambda x: (x["conversion_prob"], x.get("fleet_bundle_roi_inr", x["expected_roi_inr"])), reverse=True)
    selected = scored[:total_slots]

    # Allocate Day 1 .. Day N sequentially so highest-conversion vehicles are called earliest
    schedule: list[dict[str, Any]] = []
    flat_items: list[dict[str, Any]] = []
    idx = 0
    for day_num, cdate in enumerate(campaign_days, 1):
        day_items = selected[idx : idx + daily_cap]
        idx += daily_cap
        for rank_in_day, item in enumerate(day_items, 1):
            item["campaign_day"] = day_num
            item["assigned_call_date"] = cdate
            item["day_rank"] = rank_in_day
            flat_items.append(item)
        schedule.append({
            "day_num": day_num,
            "call_date": cdate,
            "call_count": len(day_items),
            "expected_conversions": round(sum(x["conversion_prob"] for x in day_items), 1),
            "expected_revenue_inr": round(sum(x.get("fleet_bundle_roi_inr", x["expected_roi_inr"]) for x in day_items)),
            "items": day_items,
        })

    enrich_with_campaign_status(conn, flat_items, campaign_id=campaign_id)
    by_bucket: dict[str, int] = {}
    for it in flat_items:
        b = it.get("priority_bucket") or "Other"
        by_bucket[b] = by_bucket.get(b, 0) + 1

    return {
        "start_date": s_dt,
        "end_date": e_dt,
        "campaign_id": campaign_id,
        "bundle_by_owner": bundle_by_owner,
        "suppressed_cooldown_count": len(suppressed),
        "num_days": len(campaign_days),
        "daily_cap": daily_cap,
        "total_calls": len(flat_items),
        "bundled_vehicles_covered": sum(int(x.get("fleet_bundle_count", 1)) for x in flat_items),
        "expected_conversions": round(sum(x["conversion_prob"] for x in flat_items), 1),
        "expected_revenue_inr": round(sum(x.get("fleet_bundle_roi_inr", x["expected_roi_inr"]) for x in flat_items)),
        "avg_conversion_prob": round(sum(x["conversion_prob"] for x in flat_items) / max(1, len(flat_items)), 3),
        "breakdown_by_bucket": by_bucket,
        "schedule": schedule,
        "items": flat_items,
    }


def get_consumables_forecast(conn: sqlite3.Connection, days_ahead: int = 15) -> dict[str, Any]:
    """Forecast OEM lubricant & filter demand for Talivata Main Store over next N days."""
    cutoff_dt = _add_days(SNAPSHOT_DATE, days_ahead)
    due_vehs = conn.execute(
        """
        SELECT platform, major_overhaul_due, is_cng_ev_bus, last_disposition
        FROM vehicles_master
        WHERE is_vecv_oem = 0 AND is_b2b_quarantined = 0 AND (
            last_disposition = 'Booked'
            OR pm_status = 'PM Due Window'
            OR major_overhaul_due = 1
            OR (predicted_next_pm_dt IS NOT NULL AND predicted_next_pm_dt <= ?)
            OR (predicted_next_fs_dt IS NOT NULL AND predicted_next_fs_dt <= ?)
        )
        """,
        (cutoff_dt, cutoff_dt),
    ).fetchall()

    # Load real BOM items from Item Report per platform
    bom_rows = conn.execute(
        """
        SELECT platform, material_code, material_desc, aggregate_name, avg_qty, median_mrp, usage_count
        FROM model_bom_summary
        ORDER BY platform, usage_count DESC
        """
    ).fetchall()
    bom_by_plat: dict[str, list[dict[str, Any]]] = {}
    for br in bom_rows:
        bom_by_plat.setdefault(br["platform"], []).append(dict(br))

    # Weight: Booked = 0.85 arrival prob, Due/Major = 0.25 expected arrival in 15d
    demand: dict[str, dict[str, Any]] = {}
    booked_cnt = 0
    pipeline_cnt = 0
    for v in due_vehs:
        w = 0.85 if v["last_disposition"] == "Booked" else 0.25
        if v["last_disposition"] == "Booked":
            booked_cnt += 1
        else:
            pipeline_cnt += 1
        plat = v["platform"] or "LD_DIESEL"
        for b in bom_by_plat.get(plat, [])[:6]:
            mc = b["material_code"]
            if mc not in demand:
                demand[mc] = {
                    "material_code": mc,
                    "material_desc": b["material_desc"],
                    "aggregate_name": b["aggregate_name"],
                    "est_qty": 0.0,
                    "unit_mrp": b["median_mrp"],
                    "est_value_inr": 0.0,
                }
            q = float(b["avg_qty"] or 1.0) * w
            demand[mc]["est_qty"] += q
            demand[mc]["est_value_inr"] += q * float(b["median_mrp"] or 0.0)

    items = sorted(demand.values(), key=lambda x: x["est_value_inr"], reverse=True)[:20]
    for it in items:
        it["est_qty"] = round(it["est_qty"], 1)
        it["est_value_inr"] = round(it["est_value_inr"], 0)

    return {
        "days_ahead": days_ahead,
        "booked_vehicles": booked_cnt,
        "pipeline_due_vehicles": pipeline_cnt,
        "total_est_stock_value_inr": round(sum(x["est_value_inr"] for x in items)),
        "items": items,
    }


def _srm_month_sort_key(cal_month: str | None) -> tuple[int, int]:
    """Convert 'DEC 2026' -> (2026, 12) for descending chronological sort."""
    if not cal_month:
        return (0, 0)
    m_map = {
        "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
        "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
    }
    parts = cal_month.upper().split()
    if len(parts) == 2 and parts[0][:3] in m_map and parts[1].isdigit():
        return (int(parts[1]), m_map[parts[0][:3]])
    return (0, 0)


def get_vecv_srm_dashboard(
    conn: sqlite3.Connection,
    month: str = "ALL",
    tab: str = "open",
    process_type: str = "ALL",
    search: str = "",
    campaign_id: int | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    """Replicate VECV BI SRM funnel KPIs enriched with verified CRM phones & live CRE tracking."""
    raw_rows = conn.execute(
        """
        SELECT
            s.*,
            v.veh_key AS vm_veh_key,
            v.customer_name,
            v.owner_phone,
            v.driver_phone,
            v.phone_source,
            v.priority_bucket,
            v.ltv_6080_inr,
            v.est_ticket_inr,
            v.last_6080_visit_dt,
            v.visits_6080,
            v.last_odo AS vm_last_odo,
            v.projected_odo,
            v.pm_status,
            v.days_25km_1y,
            v.is_6080_vehicle,
            v.is_cng_ev_bus,
            v.recommended_template,
            v.revenue_at_risk_score
        FROM srm_leads s
        LEFT JOIN vehicles_master v ON s.chassis_no = v.chassis_no
        ORDER BY
            (CASE WHEN s.booking_taken = 1 AND s.converted = 0 THEN 0
                  WHEN s.converted = 0 AND COALESCE(s.lead_status, '') NOT IN ('No Service', 'SYSTEM REMOVED') THEN 1
                  WHEN s.lost_customer = 1 THEN 2
                  WHEN s.converted = 1 THEN 3
                  ELSE 4 END),
            COALESCE(s.service_due_dt, '9999-12-31') ASC,
            COALESCE(v.est_ticket_inr, 0) DESC
        """
    ).fetchall()

    # Deduplicate in case a chassis appears >1 time in vehicles_master
    seen_keys: set[str] = set()
    all_rows: list[dict[str, Any]] = []
    for rr in raw_rows:
        sk = rr["srm_key"]
        if sk in seen_keys:
            continue
        seen_keys.add(sk)
        d = dict(rr)
        d["veh_key"] = d.get("vm_veh_key") or d["chassis_no"]
        d["crm_matched"] = 1 if d.get("vm_veh_key") else 0
        d["has_phone"] = 1 if (d.get("owner_phone") or d.get("driver_phone")) else 0
        last_6080 = d.get("last_6080_visit_dt")
        srm_dt = d.get("last_service_dt")
        srm_km = d.get("last_service_km")
        vm_odo = d.get("vm_last_odo")
        d["newer_pan_india_service"] = 1 if (
            (srm_dt and (not last_6080 or srm_dt > last_6080))
            or (srm_km is not None and vm_odo is not None and srm_km > vm_odo + 1000)
        ) else 0
        d["is_booked_no_show"] = 1 if (d.get("booking_taken") == 1 and d.get("converted") != 1) else 0
        ls = d.get("lead_status") or ""
        d["is_closed"] = 1 if (d.get("converted") != 1 and ls in ("No Service", "SYSTEM REMOVED")) else 0
        d["is_open_actionable"] = 1 if (d.get("converted") != 1 and ls not in ("No Service", "SYSTEM REMOVED")) else 0
        d["is_pending"] = 1 if (d.get("converted") != 1 and ls in ("Pending", "Pending Try Again", "Try Again", "Try Again Contacted", "Follow up", "Pending Follow up")) else 0
        all_rows.append(d)

    months = sorted({r["cal_month"] for r in all_rows if r.get("cal_month")}, key=_srm_month_sort_key, reverse=True)
    process_types = sorted({r["process_type"] for r in all_rows if r.get("process_type")})

    def _compute_kpi(subset: list[dict[str, Any]]) -> dict[str, Any]:
        tot = len(subset)
        att = sum(1 for r in subset if (r.get("attempts") or 0) > 0 or r.get("first_attempted_dt"))
        bkg = sum(1 for r in subset if r.get("booking_taken") == 1)
        conv = sum(1 for r in subset if r.get("converted") == 1)
        bns = sum(1 for r in subset if r["is_booked_no_show"] == 1)
        opn = sum(1 for r in subset if r["is_open_actionable"] == 1)
        pend = sum(1 for r in subset if r["is_pending"] == 1)
        lost = sum(1 for r in subset if r.get("lost_customer") == 1)
        cls = sum(1 for r in subset if r["is_closed"] == 1)
        matched = sum(1 for r in subset if r["crm_matched"] == 1)
        with_ph = sum(1 for r in subset if r["has_phone"] == 1)
        tel_on = sum(1 for r in subset if (r.get("telematics_enabled") or "").upper() == "Y")
        drift = sum(1 for r in subset if r["newer_pan_india_service"] == 1)
        est_pipe = sum(float(r.get("est_ticket_inr") or 18000.0) for r in subset if r["is_open_actionable"] == 1)
        bns_val = sum(float(r.get("est_ticket_inr") or 18000.0) for r in subset if r["is_booked_no_show"] == 1)
        return {
            "total_leads": tot,
            "attempted_leads": att,
            "attempted_pct": round(100.0 * att / tot, 1) if tot else 0.0,
            "booked_leads": bkg,
            "booking_pct": round(100.0 * bkg / tot, 1) if tot else 0.0,
            "converted_leads": conv,
            "conversion_pct": round(100.0 * conv / tot, 1) if tot else 0.0,
            "conversion_potential_pct": round(100.0 * (conv + opn) / tot, 1) if tot else 0.0,
            "booked_no_shows": bns,
            "open_actionable": opn,
            "pending_leads": pend,
            "lost_customers": lost,
            "closed_leads": cls,
            "crm_matched": matched,
            "with_phone": with_ph,
            "crm_phone_coverage_pct": round(100.0 * with_ph / matched, 1) if matched else 0.0,
            "telematics_enabled_count": tel_on,
            "newer_pan_india_service_count": drift,
            "est_pipeline_inr": round(est_pipe, 0),
            "booked_no_show_value_inr": round(bns_val, 0),
        }

    # Monthly Funnel respects process_type only so user can click any month row
    pt_filtered = [
        r for r in all_rows
        if process_type.upper() == "ALL" or (r.get("process_type") or "").upper() == process_type.upper()
    ]
    monthly_funnel = []
    for m in months:
        m_rows = [r for r in pt_filtered if r.get("cal_month") == m]
        mk = _compute_kpi(m_rows)
        mk["month"] = m
        monthly_funnel.append(mk)

    # Filter by month & process_type for main KPIs & tabs
    scoped = [
        r for r in pt_filtered
        if month.upper() == "ALL" or (r.get("cal_month") or "").upper() == month.upper()
    ]
    if search.strip():
        q = search.strip().lower()
        scoped = [
            r for r in scoped
            if q in (r.get("chassis_no") or "").lower()
            or q in (r.get("reg_no") or "").lower()
            or q in (r.get("customer_name") or "").lower()
            or q in (r.get("owner_phone") or "").lower()
            or q in (r.get("driver_phone") or "").lower()
            or q in (r.get("booking_id") or "").lower()
            or q in (r.get("jc_ro_no") or "").lower()
        ]

    kpis = _compute_kpi(scoped)

    # Breakdowns
    lead_status_counts: dict[str, int] = {}
    call_status_counts: dict[str, int] = {}
    for r in scoped:
        lk = r.get("lead_status") or "Unknown"
        ck = r.get("last_call_status") or "Unattempted"
        lead_status_counts[lk] = lead_status_counts.get(lk, 0) + 1
        call_status_counts[ck] = call_status_counts.get(ck, 0) + 1

    tab_counts = {
        "open": sum(1 for r in scoped if r["is_open_actionable"] == 1),
        "booked_no_show": sum(1 for r in scoped if r["is_booked_no_show"] == 1),
        "pending": sum(1 for r in scoped if r["is_pending"] == 1),
        "converted": sum(1 for r in scoped if r.get("converted") == 1),
        "lost": sum(1 for r in scoped if r.get("lost_customer") == 1),
        "closed": sum(1 for r in scoped if r["is_closed"] == 1),
        "all": len(scoped),
    }

    t = tab.lower()
    if t == "open":
        items = [r for r in scoped if r["is_open_actionable"] == 1]
    elif t == "booked_no_show":
        items = [r for r in scoped if r["is_booked_no_show"] == 1]
    elif t == "pending":
        items = [r for r in scoped if r["is_pending"] == 1]
    elif t == "converted":
        items = [r for r in scoped if r.get("converted") == 1]
    elif t == "lost":
        items = [r for r in scoped if r.get("lost_customer") == 1]
    elif t == "closed":
        items = [r for r in scoped if r["is_closed"] == 1]
    else:
        items = list(scoped)

    items = items[:limit]
    enrich_with_campaign_status(conn, items, campaign_id=campaign_id)

    return {
        "filters": {"month": month, "tab": tab, "process_type": process_type, "search": search},
        "months": months,
        "process_types": process_types,
        "kpis": kpis,
        "monthly_funnel": monthly_funnel,
        "tab_counts": tab_counts,
        "lead_status_breakdown": sorted(
            [{"status": k, "count": v} for k, v in lead_status_counts.items()],
            key=lambda x: x["count"],
            reverse=True,
        ),
        "call_status_breakdown": sorted(
            [{"status": k, "count": v} for k, v in call_status_counts.items()],
            key=lambda x: x["count"],
            reverse=True,
        ),
        "count": len(items),
        "items": items,
    }
