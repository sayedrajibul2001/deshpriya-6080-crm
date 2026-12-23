"""Deterministic, idempotent 7-source ETL and scoring engine for Deshpriya 6080 CRM."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3
import time
from typing import Any

import pandas as pd

from backend.config import (
    BASE_DIR,
    DB_PATH,
    GATE_REGISTER_DROP_COLS,
    SEGMENT_MEDIAN_KM_DAY,
    SNAPSHOT_DATE,
    VECV_OEM_CUSTOMER_EXACT,
)
from backend.database import db_session, init_db
from backend.hygiene import (
    UnionFind,
    clean_upper,
    decode_vin_obd,
    haversine_km,
    is_b2b_garage_name,
    is_cng_ev_bus,
    is_local_medinipur_rto,
    name_similarity,
    normalize_customer_name,
    normalize_phone,
    parse_number,
    strip_bom,
)
from backend.schedules import (
    PLATFORM_SPECS,
    classify_platform,
    get_fs_targets,
    get_major_interval_km,
    get_oem_lubricant_quote,
    get_pm_interval_km,
    seed_maintenance_schedules,
)

SOURCE_FILES = {
    "gate_register": "Gate Register 6080.XLSX",
    "ageing": "Customer Aeging Report 6080-81.XLSX",
    "free_service": "Free Service Opputunities - Sheet1.csv",
    "density": "density merged.csv",
    "visit_25km": "VISIT 1Y 25KM.csv",
    "item_report": "Item Report Historical ALLTIME.csv",
    "bi_srm": "BI SRM Report.csv",
}


def _to_iso_dt(val: Any, dayfirst: bool = True, fmt: str | None = None) -> str | None:
    """Convert raw date/timestamp to ISO YYYY-MM-DD HH:MM:SS or YYYY-MM-DD."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, (pd.Timestamp, datetime)):
        if pd.isna(val):
            return None
        if val.hour == 0 and val.minute == 0 and val.second == 0:
            return val.strftime("%Y-%m-%d")
        return val.strftime("%Y-%m-%d %H:%M:%S")
    s = strip_bom(val)
    if not s:
        return None
    try:
        if fmt:
            dt = pd.to_datetime(s, format=fmt, errors="coerce")
        else:
            dt = pd.to_datetime(s, dayfirst=dayfirst, errors="coerce")
        if pd.isna(dt):
            return None
        if dt.hour == 0 and dt.minute == 0 and dt.second == 0:
            return dt.strftime("%Y-%m-%d")
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def _to_iso_date(val: Any, dayfirst: bool = True, fmt: str | None = None) -> str | None:
    iso = _to_iso_dt(val, dayfirst=dayfirst, fmt=fmt)
    return iso[:10] if iso else None


def _days_between(d1: str | None, d2: str | None) -> int | None:
    if not d1 or not d2:
        return None
    try:
        dt1 = datetime.strptime(d1[:10], "%Y-%m-%d")
        dt2 = datetime.strptime(d2[:10], "%Y-%m-%d")
        return (dt2 - dt1).days
    except ValueError:
        return None


def _add_days(d: str | None, days: float | int) -> str | None:
    if not d:
        return None
    try:
        dt = datetime.strptime(d[:10], "%Y-%m-%d") + timedelta(days=int(round(days)))
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return None


def _add_months(d: str | None, months: int) -> str | None:
    if not d:
        return None
    try:
        dt = datetime.strptime(d[:10], "%Y-%m-%d")
        y = dt.year + (dt.month - 1 + months) // 12
        m = (dt.month - 1 + months) % 12 + 1
        day = min(dt.day, [31, 29 if y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1])
        return f"{y:04d}-{m:02d}-{day:02d}"
    except ValueError:
        return None


def _get_active_blacklist(conn: sqlite3.Connection) -> set[str]:
    return {
        r["phone_e164"]
        for r in conn.execute("SELECT phone_e164 FROM phone_blacklist WHERE status='active'").fetchall()
    }


def ingest_gate_register(conn: sqlite3.Connection, file_path: Path) -> tuple[int, int]:
    """Ingest Gate Register 6080.XLSX dropping dead columns and upserting visits."""
    t0 = time.time()
    df = pd.read_excel(file_path, dtype=str)
    df.columns = [strip_bom(c) for c in df.columns]
    drop_cols = [c for c in df.columns if c in GATE_REGISTER_DROP_COLS]
    if drop_cols:
        df = df.drop(columns=drop_cols)

    # Parse date columns vectorized for speed
    t0_s = pd.to_datetime(df["T0 Date & Time(DD/MM"], dayfirst=True, errors="coerce")
    t1_s = pd.to_datetime(df["T1 Date & Time(DD/MM"], dayfirst=True, errors="coerce")
    t2_s = pd.to_datetime(df["T2 Date & Time(DD/MM"], dayfirst=True, errors="coerce")
    exp_s = pd.to_datetime(df["Expected Date & Time"], dayfirst=True, errors="coerce")
    t3_s = pd.to_datetime(df["T3 Date & Time(DD/MM"], dayfirst=True, errors="coerce")
    t4_s = pd.to_datetime(df["T4 Date & Time(DD/MM"], dayfirst=True, errors="coerce")
    t5_s = pd.to_datetime(df["T5 Date & Time(DD/MM"], dayfirst=True, errors="coerce")
    t6_s = pd.to_datetime(df["T6 Date & Time(DD/MM"], dayfirst=True, errors="coerce")

    def fmt_series(s: pd.Series) -> list[str | None]:
        return [None if pd.isna(v) else v.strftime("%Y-%m-%d %H:%M:%S") for v in s]

    t0_list = fmt_series(t0_s)
    t1_list = fmt_series(t1_s)
    t2_list = fmt_series(t2_s)
    exp_list = fmt_series(exp_s)
    t3_list = fmt_series(t3_s)
    t4_list = fmt_series(t4_s)
    t5_list = fmt_series(t5_s)
    t6_list = fmt_series(t6_s)

    before_cnt = conn.execute("SELECT COUNT(*) FROM visits").fetchone()[0]
    rows_to_insert: list[tuple[Any, ...]] = []
    seen_t0_keys: dict[str, int] = defaultdict(int)

    records = df.to_dict(orient="records")
    for idx, rec in enumerate(records):
        ch = clean_upper(rec.get("Chassis No."))
        reg = clean_upper(rec.get("Registration Number"))
        veh_key = ch if ch else reg
        if not veh_key:
            continue
        jc = strip_bom(rec.get("JC No."))
        t0_dt = t0_list[idx]
        t1_dt = t1_list[idx]
        visit_dt = t1_dt or t0_dt
        if jc:
            visit_key = f"JC|{jc}"
        else:
            base = f"T0|{veh_key}|{t0_dt or 'NA'}"
            seen_t0_keys[base] += 1
            visit_key = f"{base}|{seen_t0_keys[base]}"

        t4_t1_hrs = None
        if t1_s.iloc[idx] is not pd.NaT and t4_s.iloc[idx] is not pd.NaT and not pd.isna(t1_s.iloc[idx]) and not pd.isna(t4_s.iloc[idx]):
            diff = (t4_s.iloc[idx] - t1_s.iloc[idx]).total_seconds() / 3600.0
            if diff >= 0:
                t4_t1_hrs = round(diff, 2)

        t0_src = clean_upper(rec.get("T0 Source"))
        is_walkaway = 1 if (not jc and t0_src == "APP") else 0

        rows_to_insert.append((
            visit_key,
            strip_bom(rec.get("PLANT CODE")),
            strip_bom(rec.get("Plant Description")),
            veh_key,
            ch or None,
            reg or None,
            strip_bom(rec.get("Customer Name")),
            strip_bom(rec.get("Driver Name")),
            normalize_phone(rec.get("Driver Number")),
            strip_bom(rec.get("Bay")),
            strip_bom(rec.get("Service Advisor Name")),
            t0_src or None,
            t0_dt,
            jc or None,
            strip_bom(rec.get("JC Type")) or None,
            parse_number(rec.get("Mileage"), None),
            clean_upper(rec.get("Mileage Unit")) or None,
            clean_upper(rec.get("T1 Source")) or None,
            clean_upper(rec.get("T2 Source")) or None,
            t1_dt,
            t2_list[idx],
            exp_list[idx],
            t3_list[idx],
            t4_list[idx],
            t5_list[idx],
            t6_list[idx],
            visit_dt,
            t4_t1_hrs,
            parse_number(rec.get("Total FRT"), None),
            strip_bom(rec.get("Status Of Veh.")) or None,
            strip_bom(rec.get("Invoice No.")) or None,
            strip_bom(rec.get("Model")) or None,
            clean_upper(rec.get("Segment")) or None,
            is_walkaway,
        ))

    conn.executemany(
        """
        INSERT OR REPLACE INTO visits (
            visit_key, plant_code, plant_desc, veh_key, chassis_no, reg_no,
            customer_name, driver_name, driver_phone, bay, service_advisor,
            t0_source, t0_dt, jc_no, jc_type, mileage, mileage_unit,
            t1_source, t2_source, t1_dt, t2_dt, expected_dt,
            t3_dt, t4_dt, t5_dt, t6_dt, visit_dt, t4_t1_hours,
            total_frt, status_of_veh, invoice_no, model, segment, is_unbilled_walkaway
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows_to_insert,
    )
    after_cnt = conn.execute("SELECT COUNT(*) FROM visits").fetchone()[0]
    delta = after_cnt - before_cnt
    conn.execute(
        "INSERT INTO ingest_runs(run_at, source_name, rows_read, rows_upserted, delta_rows, duration_sec) VALUES (datetime('now'), ?, ?, ?, ?, ?)",
        ("Gate Register 6080.XLSX", len(df), len(rows_to_insert), delta, round(time.time() - t0, 2)),
    )
    return len(rows_to_insert), delta


def ingest_ageing_report(conn: sqlite3.Connection, file_path: Path) -> tuple[int, int]:
    """Ingest Customer Aeging Report 6080-81.XLSX, strictly eliminating SAP footer row."""
    t0 = time.time()
    df = pd.read_excel(file_path, dtype=str)
    df.columns = [strip_bom(c) for c in df.columns]
    # Hard guardrail: drop any row where Profit Centre IS NULL or Invoice Date IS NULL
    df["pc_clean"] = df["Profit Centre"].map(strip_bom)
    df["inv_dt_parsed"] = pd.to_datetime(df["Invoice Date"], errors="coerce")
    valid = df[(df["pc_clean"] != "") & (df["inv_dt_parsed"].notna())].copy()

    before_cnt = conn.execute("SELECT COUNT(*) FROM ageing_invoices").fetchone()[0]
    rows: list[tuple[Any, ...]] = []
    seen_keys: dict[str, int] = defaultdict(int)

    for rec in valid.to_dict(orient="records"):
        pc = rec["pc_clean"]
        plant = pc[4:8] if len(pc) >= 8 else ""
        stream = pc[8:10] if len(pc) >= 10 else ""
        is_retail = 0 if stream == "00" else 1
        fi_inv = strip_bom(rec.get("FI Invoice Number"))
        sales_inv = strip_bom(rec.get("Sales Invoice Number"))
        base_key = f"{fi_inv}|{sales_inv}|{pc}"
        seen_keys[base_key] += 1
        inv_key = base_key if seen_keys[base_key] == 1 else f"{base_key}|{seen_keys[base_key]}"
        inv_dt = rec["inv_dt_parsed"].strftime("%Y-%m-%d")
        rows.append((
            inv_key,
            strip_bom(rec.get("Customer Code")),
            strip_bom(rec.get("Name")),
            fi_inv,
            sales_inv,
            inv_dt,
            pc,
            plant,
            stream,
            is_retail,
            parse_number(rec.get("Grand Total"), 0.0) or 0.0,
        ))

    conn.executemany(
        """
        INSERT OR REPLACE INTO ageing_invoices (
            invoice_key, customer_code, customer_name, fi_invoice_no, sales_invoice_no,
            invoice_date, profit_centre, plant, stream, is_retail, grand_total
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    after_cnt = conn.execute("SELECT COUNT(*) FROM ageing_invoices").fetchone()[0]
    delta = after_cnt - before_cnt
    conn.execute(
        "INSERT INTO ingest_runs(run_at, source_name, rows_read, rows_upserted, delta_rows, duration_sec) VALUES (datetime('now'), ?, ?, ?, ?, ?)",
        ("Customer Aeging Report 6080-81.XLSX", len(df), len(rows), delta, round(time.time() - t0, 2)),
    )
    return len(rows), delta


def ingest_free_service_opp(conn: sqlite3.Connection, file_path: Path) -> tuple[int, int]:
    """Ingest and deduplicate Free Service Opputunities - Sheet1.csv."""
    t0 = time.time()
    df = pd.read_csv(file_path, dtype=str, encoding="utf-8-sig", low_memory=False)
    df.columns = [strip_bom(c) for c in df.columns]

    before_cnt = conn.execute("SELECT COUNT(*) FROM free_service_opp").fetchone()[0]
    dedup: dict[str, tuple[Any, ...]] = {}
    for rec in df.to_dict(orient="records"):
        ch = clean_upper(rec.get("Chassis no."))
        if not ch:
            continue
        mil = parse_number(rec.get("Mileage"), 0.0) or 0.0
        row_tuple = (
            ch,
            strip_bom(rec.get("Last visited Dealer for Service")),
            strip_bom(rec.get("Customer name")),
            normalize_phone(rec.get("Customer Contact No.")),
            clean_upper(rec.get("Registration No.")) or None,
            strip_bom(rec.get("Model Code")),
            _to_iso_date(rec.get("Vehicle Invoice Date"), dayfirst=True),
            _to_iso_date(rec.get("1st Free Service Date"), dayfirst=True),
            parse_number(rec.get("1st Free Service Odometer"), None),
            _to_iso_date(rec.get("2nd Free Service Date"), dayfirst=True),
            parse_number(rec.get("2nd Free Service Odometer"), None),
            _to_iso_date(rec.get("3rd Free Service Date"), dayfirst=True),
            parse_number(rec.get("3rd Free Service Odometer"), None),
            int(parse_number(rec.get("No. of Visit in 1 yr"), 0) or 0),
            int(parse_number(rec.get("No. of Visit in 6 Months"), 0) or 0),
            mil,
        )
        # Keep duplicate row with highest odometer/richest coupon info
        prev = dedup.get(ch)
        if prev is None or (mil >= (prev[15] or 0.0)):
            dedup[ch] = row_tuple

    rows = list(dedup.values())
    conn.executemany(
        """
        INSERT OR REPLACE INTO free_service_opp (
            chassis_no, last_visited_dealer, customer_name, owner_phone, reg_no, model_code,
            vehicle_invoice_date, fs1_date, fs1_odo, fs2_date, fs2_odo, fs3_date, fs3_odo,
            visits_1y, visits_6m, mileage
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    after_cnt = conn.execute("SELECT COUNT(*) FROM free_service_opp").fetchone()[0]
    delta = after_cnt - before_cnt
    conn.execute(
        "INSERT INTO ingest_runs(run_at, source_name, rows_read, rows_upserted, delta_rows, duration_sec) VALUES (datetime('now'), ?, ?, ?, ?, ?)",
        ("Free Service Opputunities - Sheet1.csv", len(df), len(rows), delta, round(time.time() - t0, 2)),
    )
    return len(rows), delta


def ingest_telematics(conn: sqlite3.Connection, density_path: Path, visit25_path: Path) -> tuple[int, int]:
    """Merge density merged.csv and VISIT 1Y 25KM.csv into telematics_unified."""
    t0 = time.time()
    d_df = pd.read_csv(density_path, dtype=str, encoding="utf-8-sig", low_memory=False)
    d_df.columns = [strip_bom(c) for c in d_df.columns]
    v_df = pd.read_csv(visit25_path, dtype=str, encoding="utf-8-sig", low_memory=False)
    v_df.columns = [strip_bom(c) for c in v_df.columns]

    before_cnt = conn.execute("SELECT COUNT(*) FROM telematics_unified").fetchone()[0]
    merged: dict[str, dict[str, Any]] = {}

    def ensure(ch: str) -> dict[str, Any]:
        if ch not in merged:
            merged[ch] = {
                "chassis_no": ch,
                "mpg_model": None,
                "s_code": None,
                "division": None,
                "fuel_type": None,
                "total_instances_1y": 0,
                "total_days_25km_1y": 0,
                "job_card_count": 0,
                "last_visited_dealer_code": None,
                "last_visited_dealer_name": None,
                "last_visited_gate_dt": None,
                "last_visited_jc_no": None,
                "selling_dealer_code": None,
                "selling_dealer_name": None,
                "last_service_dealer_code": None,
                "last_service_dealer_name": None,
                "customer_name": None,
                "owner_phone": None,
                "reg_no": None,
                "driver_name": None,
                "driver_phone": None,
                "latitude": None,
                "longitude": None,
                "haversine_km": None,
            }
        return merged[ch]

    # Process density merged (note: Source.Name Data_new(1)..(12), track latest source number)
    for rec in d_df.to_dict(orient="records"):
        ch = clean_upper(rec.get("chasisno"))
        if not ch:
            continue
        m = ensure(ch)
        lat = parse_number(rec.get("latitude"), None)
        lon = parse_number(rec.get("longitude"), None)
        dist = haversine_km(lat, lon)
        if dist is not None and (m["haversine_km"] is None or dist < m["haversine_km"]):
            m["latitude"] = lat
            m["longitude"] = lon
            m["haversine_km"] = dist
        m["mpg_model"] = strip_bom(rec.get("Model")) or m["mpg_model"]
        m["division"] = clean_upper(rec.get("vehicleDivisionDescription")) or m["division"]
        m["fuel_type"] = clean_upper(rec.get("fueltype")) or m["fuel_type"]
        m["selling_dealer_code"] = clean_upper(rec.get("sellingDealerPlantCode")) or m["selling_dealer_code"]
        m["selling_dealer_name"] = strip_bom(rec.get("sellingDealerPlantName")) or m["selling_dealer_name"]
        m["last_service_dealer_code"] = clean_upper(rec.get("lastServiceDealerPlantCode")) or m["last_service_dealer_code"]
        m["last_service_dealer_name"] = strip_bom(rec.get("lastServiceDealerPlantName")) or m["last_service_dealer_name"]

    # Parse VISIT 1Y 25KM dates vectorized and deduplicate monthly Source.Name rows per chassis
    v_dt_series = pd.to_datetime(v_df["LastVisited_GateEntryTime"], dayfirst=True, errors="coerce")
    v_dt_strs = [None if pd.isna(x) else x.strftime("%Y-%m-%d %H:%M:%S") for x in v_dt_series]
    monthly_25km: dict[tuple[str, str], tuple[int, int]] = {}

    for idx, rec in enumerate(v_df.to_dict(orient="records")):
        ch = clean_upper(rec.get("chassisno"))
        if not ch:
            continue
        m = ensure(ch)
        m["mpg_model"] = strip_bom(rec.get("MPG")) or m["mpg_model"]
        m["s_code"] = strip_bom(rec.get("S Code")) or m["s_code"]
        src_month = strip_bom(rec.get("Source.Name")) or f"ROW{idx}"
        ti_val = int(parse_number(rec.get("Total_Instances"), 0) or 0)
        ud_val = int(parse_number(rec.get("Unique_Date"), 0) or 0)
        prev_ti, prev_ud = monthly_25km.get((ch, src_month), (0, 0))
        monthly_25km[(ch, src_month)] = (max(prev_ti, ti_val), max(prev_ud, ud_val))
        jc_cnt = int(parse_number(rec.get("JobCardCount"), 0) or 0)
        m["job_card_count"] = max(m["job_card_count"], jc_cnt)

        gate_dt = v_dt_strs[idx]
        d_code = clean_upper(rec.get("LastVisited_Dealer_code"))
        d_name = strip_bom(rec.get("LastVisited_Dealer_Name"))
        if gate_dt and (m["last_visited_gate_dt"] is None or gate_dt >= m["last_visited_gate_dt"]):
            m["last_visited_gate_dt"] = gate_dt
            m["last_visited_dealer_code"] = d_code or m["last_visited_dealer_code"]
            m["last_visited_dealer_name"] = d_name or m["last_visited_dealer_name"]
            m["last_visited_jc_no"] = strip_bom(rec.get("LastVisited_JobCardNumber")) or m["last_visited_jc_no"]
        elif not m["last_visited_dealer_code"] and d_code:
            m["last_visited_dealer_code"] = d_code
            m["last_visited_dealer_name"] = d_name

        cn = strip_bom(rec.get("customerName"))
        if cn:
            m["customer_name"] = cn
        op = normalize_phone(rec.get("customerContactNo"))
        if op:
            m["owner_phone"] = op
        reg = clean_upper(rec.get("registrationNo"))
        if reg:
            m["reg_no"] = reg
        dn = strip_bom(rec.get("drivername"))
        if dn:
            m["driver_name"] = dn
        dp = normalize_phone(rec.get("drivernumber"))
        if dp:
            m["driver_phone"] = dp

    for (ch, _), (ti_v, ud_v) in monthly_25km.items():
        merged[ch]["total_instances_1y"] += ti_v
        merged[ch]["total_days_25km_1y"] += ud_v
    for ch in merged:
        merged[ch]["total_days_25km_1y"] = min(365, merged[ch]["total_days_25km_1y"])

    # Enforce owner-wins on telematics itself
    rows_to_insert: list[tuple[Any, ...]] = []
    for ch, m in merged.items():
        if m["owner_phone"] and m["driver_phone"] == m["owner_phone"]:
            m["driver_phone"] = None

        is_b2b = 0
        reason = None
        if is_b2b_garage_name(m["customer_name"]):
            is_b2b = 1
            reason = "B2B Garage / Reseller"
        elif (m["last_service_dealer_code"] or "").startswith("C") or (m["last_visited_dealer_code"] or "").startswith("C"):
            is_b2b = 1
            reason = "OEM C-Code Plant"

        rows_to_insert.append((
            ch,
            m["mpg_model"],
            m["s_code"],
            m["division"],
            m["fuel_type"],
            m["total_instances_1y"],
            m["total_days_25km_1y"],
            m["job_card_count"],
            m["last_visited_dealer_code"],
            m["last_visited_dealer_name"],
            m["last_visited_gate_dt"],
            m["last_visited_jc_no"],
            m["selling_dealer_code"],
            m["selling_dealer_name"],
            m["last_service_dealer_code"],
            m["last_service_dealer_name"],
            m["customer_name"],
            m["owner_phone"],
            m["reg_no"],
            m["driver_name"],
            m["driver_phone"],
            m["latitude"],
            m["longitude"],
            m["haversine_km"],
            is_b2b,
            reason,
        ))

    conn.executemany(
        """
        INSERT OR REPLACE INTO telematics_unified (
            chassis_no, mpg_model, s_code, division, fuel_type,
            total_instances_1y, total_days_25km_1y, job_card_count,
            last_visited_dealer_code, last_visited_dealer_name, last_visited_gate_dt, last_visited_jc_no,
            selling_dealer_code, selling_dealer_name, last_service_dealer_code, last_service_dealer_name,
            customer_name, owner_phone, reg_no, driver_name, driver_phone,
            latitude, longitude, haversine_km, is_b2b_quarantined, quarantine_reason
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows_to_insert,
    )
    after_cnt = conn.execute("SELECT COUNT(*) FROM telematics_unified").fetchone()[0]
    delta = after_cnt - before_cnt
    conn.execute(
        "INSERT INTO ingest_runs(run_at, source_name, rows_read, rows_upserted, delta_rows, duration_sec) VALUES (datetime('now'), ?, ?, ?, ?, ?)",
        ("density merged.csv + VISIT 1Y 25KM.csv", len(d_df) + len(v_df), len(rows_to_insert), delta, round(time.time() - t0, 2)),
    )
    return len(rows_to_insert), delta


def ingest_item_report(conn: sqlite3.Connection, file_path: Path) -> tuple[int, int]:
    """Ingest Item Report Historical ALLTIME.csv and build vehicle_item_intel + model_bom_summary."""
    t0 = time.time()
    df = pd.read_csv(file_path, dtype=str, encoding="utf-8-sig", low_memory=False)
    # Assign clean positional names (since SAP export leaves description columns unnamed)
    col_names = [strip_bom(c) for c in df.columns]
    rename_pos = {
        1: "dealer_name",
        4: "model_desc",
        8: "order_type_desc",
        11: "customer_name",
        17: "material_desc",
        20: "billing_type_desc",
        23: "aggregate_name",
    }
    for pos, new_name in rename_pos.items():
        if pos < len(col_names):
            col_names[pos] = new_name
    df.columns = col_names

    inst_s = pd.to_datetime(df["Date of Installation"], format="%d.%m.%Y", errors="coerce")
    inv_s = pd.to_datetime(df["JC Invoice Day"], format="%d.%m.%Y", errors="coerce")
    fail_s = pd.to_datetime(df["Failure Date"], format="%d.%m.%Y", errors="coerce")
    inst_l = [None if pd.isna(x) else x.strftime("%Y-%m-%d") for x in inst_s]
    inv_l = [None if pd.isna(x) else x.strftime("%Y-%m-%d") for x in inv_s]
    fail_l = [None if pd.isna(x) else x.strftime("%Y-%m-%d") for x in fail_s]

    def num_col(name: str) -> list[float]:
        s = df[name].fillna("").astype(str).str.replace(",", "", regex=False).str.strip()
        return pd.to_numeric(s, errors="coerce").fillna(0.0).tolist()

    odo_l = num_col("Odometer Reading")
    qty_l = num_col("Order Quantity")
    tx_l = num_col("Total Transaction Value without Tax")
    net_l = num_col("Net Value w/o tax")
    wty_l = num_col("Value Claimed in Warranty(w/o Tax)")
    sa_l = num_col("Value Claimd in Service Agreement(w/o Tax)")
    mrp_l = num_col("Material MRP")
    tax_l = num_col("Total Tax")

    before_cnt = conn.execute("SELECT COUNT(*) FROM item_lines").fetchone()[0]

    # Pre-extract column arrays for speed across 118k rows
    dealers = df["Dealer"].map(strip_bom).tolist()
    scodes = df["1SCode"].map(strip_bom).tolist()
    ferts = df["Fert code"].map(strip_bom).tolist()
    models = df["model_desc"].map(strip_bom).tolist()
    chasses = df["Vehicle Chassis No"].map(clean_upper).tolist()
    jcs = df["Job Card Number"].map(strip_bom).tolist()
    otypes = df["Order Type"].map(clean_upper).tolist()
    otype_descs = df["order_type_desc"].map(strip_bom).tolist()
    ccodes = df["Customer"].map(strip_bom).tolist()
    cnames = df["customer_name"].map(strip_bom).tolist()
    odounits = df["Odometer Reading Unit"].map(clean_upper).tolist()
    jobs = df["Jobs"].map(strip_bom).tolist()
    mats = df["Material"].map(strip_bom).tolist()
    mat_descs = df["material_desc"].map(strip_bom).tolist()
    itypes = df["Item Type"].map(strip_bom).tolist()
    btypes = df["Billing Type"].map(clean_upper).tolist()
    btype_descs = df["billing_type_desc"].map(strip_bom).tolist()
    job_ids = df["Job ID"].map(strip_bom).tolist()
    aggs = df["aggregate_name"].map(strip_bom).tolist()
    ounits = df["Order unit"].map(strip_bom).tolist()
    phones = [normalize_phone(x) for x in df["Customer Mobile No."].tolist()]
    fs_flags = df["Free service"].map(strip_bom).tolist()

    jc_seq: dict[str, int] = defaultdict(int)
    rows: list[tuple[Any, ...]] = []
    for i in range(len(df)):
        jc = jcs[i] or f"ROW{i}"
        jc_seq[jc] += 1
        line_key = f"{jc}|{jc_seq[jc]}"
        bt = btypes[i]
        is_valid = 0 if bt == "ZSS2" else 1
        rows.append((
            line_key,
            dealers[i],
            scodes[i],
            ferts[i],
            models[i],
            chasses[i] or None,
            jcs[i] or None,
            otypes[i] or None,
            otype_descs[i] or None,
            inst_l[i],
            ccodes[i] or None,
            cnames[i] or None,
            inv_l[i],
            odo_l[i],
            odounits[i] or "KM",
            jobs[i] or None,
            mats[i] or None,
            mat_descs[i] or None,
            itypes[i] or None,
            bt or None,
            btype_descs[i] or None,
            fail_l[i],
            job_ids[i] or None,
            aggs[i] or None,
            ounits[i] or None,
            phones[i],
            qty_l[i],
            tx_l[i],
            fs_flags[i] or None,
            net_l[i],
            wty_l[i],
            sa_l[i],
            mrp_l[i],
            tax_l[i],
            is_valid,
        ))

    conn.executemany(
        """
        INSERT OR REPLACE INTO item_lines (
            line_key, dealer_code, s_code, fert_code, model_desc, chassis_no, jc_no,
            order_type, order_type_desc, install_dt, customer_code, customer_name,
            jc_invoice_dt, odometer, odo_unit, job_desc, material_code, material_desc,
            item_type, billing_type, billing_type_desc, failure_dt, job_id, aggregate_name,
            order_unit, customer_phone, order_qty, total_tx_wo_tax, free_service_flag,
            net_val_wo_tax, warranty_wo_tax, sa_wo_tax, material_mrp, total_tax, is_valid_revenue
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    after_cnt = conn.execute("SELECT COUNT(*) FROM item_lines").fetchone()[0]
    delta = after_cnt - before_cnt

    _rebuild_item_intel_and_bom(conn)

    conn.execute(
        "INSERT INTO ingest_runs(run_at, source_name, rows_read, rows_upserted, delta_rows, duration_sec) VALUES (datetime('now'), ?, ?, ?, ?, ?)",
        ("Item Report Historical ALLTIME.csv", len(df), len(rows), delta, round(time.time() - t0, 2)),
    )
    return len(rows), delta


def _rebuild_item_intel_and_bom(conn: sqlite3.Connection) -> None:
    """Aggregate item_lines into vehicle_item_intel and model_bom_summary."""
    conn.execute("DELETE FROM vehicle_item_intel")
    conn.execute("DELETE FROM model_bom_summary")

    # Build vehicle_item_intel in Python over ordered valid item_lines for rich signal extraction
    snap_90d = _add_days(SNAPSHOT_DATE, -90)
    intel: dict[str, dict[str, Any]] = {}
    bom_agg: dict[tuple[str, str], dict[str, Any]] = {}

    cur = conn.execute(
        """
        SELECT chassis_no, jc_no, order_type, install_dt, customer_code, customer_name,
               customer_phone, model_desc, jc_invoice_dt, odometer, job_desc, material_code,
               material_desc, item_type, aggregate_name, order_qty, net_val_wo_tax,
               warranty_wo_tax, total_tax, material_mrp, is_valid_revenue
        FROM item_lines
        WHERE chassis_no IS NOT NULL AND chassis_no != ''
        ORDER BY jc_invoice_dt ASC, jc_no ASC
        """
    )

    for row in cur:
        ch = row["chassis_no"]
        if ch not in intel:
            intel[ch] = {
                "chassis_no": ch,
                "install_dt": row["install_dt"],
                "model_desc": row["model_desc"],
                "customer_code": row["customer_code"],
                "customer_name": row["customer_name"],
                "customer_phone": row["customer_phone"],
                "jcs": set(),
                "last_jc_dt": None,
                "last_jc_odo": None,
                "pm_jcs": set(),
                "last_pm_dt": None,
                "last_pm_odo": None,
                "fs1_dt": None,
                "fs1_odo": None,
                "fs2_dt": None,
                "fs2_odo": None,
                "fs3_dt": None,
                "fs3_odo": None,
                "last_tm_oil_odo": None,
                "last_diff_oil_odo": None,
                "last_hub_odo": None,
                "last_coolant_odo": None,
                "last_apda_odo": None,
                "brk_90d_jcs": set(),
                "brk_all_jcs": set(),
                "agg_jcs": defaultdict(set),
                "spares_rev": 0.0,
                "labor_rev": 0.0,
                "wty_rev": 0.0,
                "total_rev": 0.0,
            }
        it = intel[ch]
        if row["install_dt"]:
            it["install_dt"] = row["install_dt"]
        if row["model_desc"]:
            it["model_desc"] = row["model_desc"]
        if row["customer_code"] and (row["customer_name"] or "").upper() != VECV_OEM_CUSTOMER_EXACT:
            it["customer_code"] = row["customer_code"]
            it["customer_name"] = row["customer_name"]
        if row["customer_phone"]:
            it["customer_phone"] = row["customer_phone"]

        if row["is_valid_revenue"] != 1:
            continue

        jc = row["jc_no"]
        dt = row["jc_invoice_dt"]
        odo = row["odometer"]
        ot = row["order_type"] or ""
        job = (row["job_desc"] or "").upper()
        mat_desc = (row["material_desc"] or "").upper()
        agg = (row["aggregate_name"] or "").upper()

        if jc:
            it["jcs"].add(jc)
        if dt and (it["last_jc_dt"] is None or dt >= it["last_jc_dt"]):
            it["last_jc_dt"] = dt
            if odo and odo > 0:
                it["last_jc_odo"] = max(it["last_jc_odo"] or 0.0, odo)

        # PM detection (scheduled PM, Free Service, or full engine oil change >= 6L)
        is_full_oil_change = (
            ("LIFE MAX" in mat_desc or "ENGINE OIL" in mat_desc)
            and ("GREEN" in mat_desc or "DIESEL" in mat_desc or "ENGINE OIL" in mat_desc)
            and (row["order_qty"] or 0) >= 6.0
        )
        if ot == "ZS02" or ot == "ZS01" or "PMS -" in job or "ALL OIL CHANGE" in job or "PREVENTIVE MAINTENANCE" in job or is_full_oil_change:
            if jc:
                it["pm_jcs"].add(jc)
            if dt and (it["last_pm_dt"] is None or dt >= it["last_pm_dt"]):
                it["last_pm_dt"] = dt
                if odo and odo > 0:
                    it["last_pm_odo"] = max(it["last_pm_odo"] or 0.0, odo)

        # FS1 / FS2 / FS3 detection
        if ot == "ZS01":
            if "FS-1" in job or "1ST FREE" in job or "1ST SERVICE" in job:
                it["fs1_dt"] = dt or it["fs1_dt"]
                if odo and odo > 0:
                    it["fs1_odo"] = odo
            elif "FS-2" in job or "2ND FREE" in job or "2ND SERVICE" in job:
                it["fs2_dt"] = dt or it["fs2_dt"]
                if odo and odo > 0:
                    it["fs2_odo"] = odo
            elif "FS-3" in job or "3RD FREE" in job or "3RD SERVICE" in job:
                it["fs3_dt"] = dt or it["fs3_dt"]
                if odo and odo > 0:
                    it["fs3_odo"] = odo

        # Major aggregate oil/service tracking
        if odo and odo > 0:
            if "TRANSMISSION OIL" in mat_desc or "GEAR OIL" in mat_desc or "T/M OIL" in job:
                it["last_tm_oil_odo"] = max(it["last_tm_oil_odo"] or 0.0, odo)
            if "DIFFERENTIAL OIL" in mat_desc or "AXLE OIL" in mat_desc:
                it["last_diff_oil_odo"] = max(it["last_diff_oil_odo"] or 0.0, odo)
            if "HUB GREAS" in job or "OIL SEAL HUB" in mat_desc:
                it["last_hub_odo"] = max(it["last_hub_odo"] or 0.0, odo)
            if "COOLANT" in mat_desc and (row["order_qty"] or 0) >= 4:
                it["last_coolant_odo"] = max(it["last_coolant_odo"] or 0.0, odo)
            if "APDA" in mat_desc or "APU" in mat_desc or "DESICCANT" in mat_desc:
                it["last_apda_odo"] = max(it["last_apda_odo"] or 0.0, odo)

        # Breakdowns
        if ot == "ZBRK" and jc:
            it["brk_all_jcs"].add(jc)
            if dt and snap_90d and dt >= snap_90d:
                it["brk_90d_jcs"].add(jc)

        if agg and agg not in ("SCHEDULED SERVICE", "MISCELLANEOUS", "NOT ASSIGNED") and jc:
            it["agg_jcs"][agg].add(jc)

        net_v = float(row["net_val_wo_tax"] or 0.0)
        wty_v = float(row["warranty_wo_tax"] or 0.0)
        tax_v = float(row["total_tax"] or 0.0)
        if row["item_type"] == "Spares":
            it["spares_rev"] += net_v
        else:
            it["labor_rev"] += net_v
        it["wty_rev"] += wty_v
        it["total_rev"] += net_v + tax_v + wty_v

        # BOM tracking for scheduled services (ZS01 / ZS02 spares)
        if ot in ("ZS01", "ZS02") and row["item_type"] == "Spares" and row["material_code"]:
            plat = classify_platform(row["model_desc"], None, None, "KM")
            bkey = (plat, row["material_code"])
            if bkey not in bom_agg:
                bom_agg[bkey] = {
                    "material_desc": row["material_desc"],
                    "aggregate_name": row["aggregate_name"],
                    "qtys": [],
                    "mrps": [],
                }
            if (row["order_qty"] or 0) > 0:
                bom_agg[bkey]["qtys"].append(float(row["order_qty"]))
            if (row["material_mrp"] or 0) > 0:
                bom_agg[bkey]["mrps"].append(float(row["material_mrp"]))

    intel_rows = []
    for ch, it in intel.items():
        repeat_agg = None
        if it["agg_jcs"]:
            top_agg, jset = max(it["agg_jcs"].items(), key=lambda kv: len(kv[1]))
            if len(jset) >= 2:
                repeat_agg = f"{top_agg} ({len(jset)}x)"
        jc_cnt = len(it["jcs"])
        avg_tkt = round(it["total_rev"] / jc_cnt, 2) if jc_cnt > 0 else 0.0
        intel_rows.append((
            ch,
            it["install_dt"],
            it["model_desc"],
            it["customer_code"],
            it["customer_name"],
            it["customer_phone"],
            jc_cnt,
            it["last_jc_dt"],
            it["last_jc_odo"],
            it["last_pm_dt"],
            it["last_pm_odo"],
            len(it["pm_jcs"]),
            it["fs1_dt"],
            it["fs1_odo"],
            it["fs2_dt"],
            it["fs2_odo"],
            it["fs3_dt"],
            it["fs3_odo"],
            it["last_tm_oil_odo"],
            it["last_diff_oil_odo"],
            it["last_hub_odo"],
            it["last_coolant_odo"],
            it["last_apda_odo"],
            len(it["brk_90d_jcs"]),
            len(it["brk_all_jcs"]),
            repeat_agg,
            round(it["spares_rev"], 2),
            round(it["labor_rev"], 2),
            round(it["wty_rev"], 2),
            round(it["total_rev"], 2),
            avg_tkt,
        ))

    conn.executemany(
        """
        INSERT INTO vehicle_item_intel (
            chassis_no, install_dt, model_desc, customer_code, customer_name, customer_phone,
            total_item_jcs, last_jc_dt, last_jc_odo, last_pm_dt, last_pm_odo, pm_count,
            fs1_dt, fs1_odo, fs2_dt, fs2_odo, fs3_dt, fs3_odo,
            last_tm_oil_odo, last_diff_oil_odo, last_hub_odo, last_coolant_odo, last_apda_odo,
            breakdowns_90d, breakdowns_all, repeat_aggregate,
            item_spares_rev, item_labor_rev, item_warranty_rev, item_total_rev, avg_jc_ticket
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        intel_rows,
    )

    bom_rows = []
    for (plat, mcode), b in bom_agg.items():
        if len(b["qtys"]) < 5:
            continue
        avg_q = round(sum(b["qtys"]) / len(b["qtys"]), 2)
        mrps = sorted(b["mrps"])
        med_mrp = mrps[len(mrps) // 2] if mrps else 0.0
        bom_rows.append((plat, mcode, b["material_desc"], b["aggregate_name"], avg_q, round(med_mrp, 2), len(b["qtys"])))

    conn.executemany(
        """
        INSERT INTO model_bom_summary (platform, material_code, material_desc, aggregate_name, avg_qty, median_mrp, usage_count)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        bom_rows,
    )


def _clean_srm_val(val: Any) -> str | None:
    s = strip_bom(val)
    if not s or s in ("#", "No data", "no data", "NULL", "null", "N/A", "-"):
        return None
    return s


def _parse_srm_date(val: Any) -> str | None:
    s = _clean_srm_val(val)
    if not s:
        return None
    # VECV BI SRM uses DD.MM.YYYY
    if len(s) >= 10 and s[2] == "." and s[5] == ".":
        return _to_iso_date(s[:10], fmt="%d.%m.%Y")
    return _to_iso_date(s, dayfirst=True)


def ingest_bi_srm(conn: sqlite3.Connection, file_path: Path) -> tuple[int, int]:
    """Ingest VECV BI SRM Report.csv (Source #8) idempotently into srm_leads."""
    t0 = time.time()
    df = pd.read_csv(file_path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    df.columns = [strip_bom(c) for c in df.columns]

    existing_keys = {
        r["srm_key"] for r in conn.execute("SELECT srm_key FROM srm_leads").fetchall()
    }
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows: list[tuple[Any, ...]] = []
    seen_new: set[str] = set()

    for _, r in df.iterrows():
        chassis = clean_upper(_clean_srm_val(r.get("Chassis No.")))
        if not chassis:
            continue
        cal_day = _parse_srm_date(r.get("Calendar Day"))
        cal_month = clean_upper(_clean_srm_val(r.get("Calendar Year/Month")))
        lead_gen_dt = _parse_srm_date(r.get("Lead Generation Date"))
        process_type = _clean_srm_val(r.get("Process Type"))
        srm_key = f"{chassis}|{lead_gen_dt or cal_day or cal_month or 'ND'}|{process_type or 'GEN'}"
        if srm_key not in existing_keys:
            seen_new.add(srm_key)

        booking_taken = 1 if (clean_upper(_clean_srm_val(r.get("Booking Taken"))) == "YES") else 0
        converted = 1 if (clean_upper(_clean_srm_val(r.get("Conversion Status"))) == "YES") else 0
        lost_customer = 1 if (clean_upper(_clean_srm_val(r.get("Lost Customer"))) == "YES") else 0
        attempts_raw = parse_number(_clean_srm_val(r.get("Attempts")))
        attempts = int(attempts_raw) if attempts_raw is not None else 0
        last_svc_km = parse_number(_clean_srm_val(r.get("Last Service Km")))

        rows.append((
            srm_key,
            chassis,
            clean_upper(_clean_srm_val(r.get("Registration Number"))),
            clean_upper(_clean_srm_val(r.get("Engine No"))),
            _clean_srm_val(r.get("Model")),
            _clean_srm_val(r.get("State.1") or r.get("State")),
            cal_day,
            cal_month,
            lead_gen_dt,
            process_type,
            _clean_srm_val(r.get("Sub Process")),
            _clean_srm_val(r.get("Service Type")),
            _clean_srm_val(r.get("Prediction Logic")),
            _parse_srm_date(r.get("Sale Date")),
            _parse_srm_date(r.get("Service Due Date")),
            _parse_srm_date(r.get("Last Service Date")),
            last_svc_km,
            _clean_srm_val(r.get("Last Service Type")),
            _clean_srm_val(r.get("Last Service Dealer")),
            _clean_srm_val(r.get("SRM Customer Type")),
            _clean_srm_val(r.get("Telematics Enabled Chassis")),
            _clean_srm_val(r.get("RR Status")),
            _clean_srm_val(r.get("Flagged Status")),
            _clean_srm_val(r.get("Lead Status")),
            _clean_srm_val(r.get("Last Call Status")),
            attempts,
            _parse_srm_date(r.get("First Attempted Date")),
            _parse_srm_date(r.get("Last Attempted Date")),
            _parse_srm_date(r.get("First Contacted Date")),
            _parse_srm_date(r.get("Last Contacted Date")),
            booking_taken,
            _clean_srm_val(r.get("Booking Id")),
            _clean_srm_val(r.get("Booking Slot")),
            _clean_srm_val(r.get("Bay No.")),
            _clean_srm_val(r.get("Booking Duration")),
            _parse_srm_date(r.get("First Booking Date")),
            _parse_srm_date(r.get("Last Booking Date")),
            converted,
            _clean_srm_val(r.get("Type of Conversion")),
            _clean_srm_val(r.get("Actual Service Type")),
            _clean_srm_val(r.get("JC/RO No.")),
            _parse_srm_date(r.get("JC/RO Open Date")),
            _parse_srm_date(r.get("JC/RO Bill Date")),
            _clean_srm_val(r.get("JC/RO Workshop")),
            lost_customer,
            _clean_srm_val(r.get("Visit Soon Case")),
            _clean_srm_val(r.get("Campaign Id")),
            _clean_srm_val(r.get("Campaign Id Description")),
            now_iso,
        ))

    conn.executemany(
        """
        INSERT OR REPLACE INTO srm_leads (
            srm_key, chassis_no, reg_no, engine_no, model, state_name,
            cal_day, cal_month, lead_gen_dt, process_type, sub_process,
            service_type, prediction_logic, sale_dt, service_due_dt,
            last_service_dt, last_service_km, last_service_type, last_service_dealer,
            srm_customer_type, telematics_enabled, rr_status, flagged_status,
            lead_status, last_call_status, attempts,
            first_attempted_dt, last_attempted_dt, first_contacted_dt, last_contacted_dt,
            booking_taken, booking_id, booking_slot, bay_no, booking_duration,
            first_booking_dt, last_booking_dt, converted, conversion_type,
            actual_service_type, jc_ro_no, jc_ro_open_dt, jc_ro_bill_dt, jc_ro_workshop,
            lost_customer, visit_soon_case, campaign_id_srm, campaign_desc_srm, updated_at
        ) VALUES (
            ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?
        )
        """,
        rows,
    )
    delta = len(seen_new)
    conn.execute(
        """
        INSERT INTO ingest_runs(run_at, source_name, rows_read, rows_upserted, delta_rows, duration_sec, notes)
        VALUES (datetime('now'), 'bi_srm', ?, ?, ?, ?, ?)
        """,
        (len(df), len(rows), delta, round(time.time() - t0, 2), file_path.name),
    )
    return len(rows), delta


def rebuild_customers_and_vehicles(conn: sqlite3.Connection) -> dict[str, int]:
    """Run Union-Find entity resolution, score all vehicles, assign P1-P5, and attribute conversions."""
    conn.execute("DELETE FROM customers_master")
    conn.execute("DELETE FROM entity_merge_candidates WHERE status = 'pending'")
    conn.execute("DELETE FROM vehicles_master")

    active_bl = _get_active_blacklist(conn)
    snap_6m_ago = _add_days(SNAPSHOT_DATE, -180)
    snap_48h_ago = _add_days(SNAPSHOT_DATE, -2)

    # 1. Aggregate visits per veh_key chronologically
    visit_rows = conn.execute(
        """
        SELECT veh_key, chassis_no, reg_no, customer_name, driver_name, driver_phone,
               t0_dt, t1_dt, visit_dt, jc_no, jc_type, mileage, mileage_unit,
               t4_t1_hours, invoice_no, model, segment, is_unbilled_walkaway
        FROM visits
        ORDER BY COALESCE(visit_dt, t0_dt) ASC, visit_key ASC
        """
    ).fetchall()

    gr_by_veh: dict[str, dict[str, Any]] = {}
    inv_to_veh: dict[str, str] = {}
    jc_to_veh: dict[str, tuple[str, str, str | None]] = {}

    for vr in visit_rows:
        vk = vr["veh_key"]
        if vk not in gr_by_veh:
            gr_by_veh[vk] = {
                "veh_key": vk,
                "chassis_no": vr["chassis_no"],
                "reg_no": vr["reg_no"],
                "last_raw_cust": None,
                "last_non_vecv_cust": None,
                "driver_name": None,
                "driver_phone": None,
                "last_visit_dt": None,
                "last_jc_dt": None,
                "last_jc_type": None,
                "last_pm_visit_dt": None,
                "last_pm_visit_odo": None,
                "last_t4_t1_hours": None,
                "visits_count": 0,
                "billed_count": 0,
                "odo_points": [],
                "last_odo": None,
                "mileage_unit": "KM",
                "model": None,
                "segment": None,
                "walkaway_2026": 0,
                "last_walkaway_dt": None,
                "invoices": set(),
            }
        g = gr_by_veh[vk]
        g["visits_count"] += 1
        if vr["chassis_no"]:
            g["chassis_no"] = vr["chassis_no"]
        if vr["reg_no"]:
            g["reg_no"] = vr["reg_no"]
        cn = (vr["customer_name"] or "").strip()
        if cn:
            g["last_raw_cust"] = cn
            if cn.upper() != VECV_OEM_CUSTOMER_EXACT:
                g["last_non_vecv_cust"] = cn
        if vr["driver_name"]:
            g["driver_name"] = vr["driver_name"]
        dp = normalize_phone(vr["driver_phone"], active_bl)
        if dp:
            g["driver_phone"] = dp
        vdt = vr["visit_dt"] or vr["t0_dt"]
        if vdt:
            g["last_visit_dt"] = vdt[:10]
        if vr["jc_no"]:
            g["billed_count"] += 1
            if vdt:
                g["last_jc_dt"] = vdt[:10]
                jc_to_veh[vr["jc_no"]] = (vk, vdt[:10], vr["invoice_no"])
            if vr["jc_type"]:
                g["last_jc_type"] = vr["jc_type"]
                if vdt and vr["jc_type"] in ("Preventive Maintenance", "Free Service"):
                    g["last_pm_visit_dt"] = vdt[:10]
                    if vr["mileage"] is not None and vr["mileage"] > 0:
                        g["last_pm_visit_odo"] = float(vr["mileage"])
            if vr["t4_t1_hours"] is not None:
                g["last_t4_t1_hours"] = vr["t4_t1_hours"]
        if vr["invoice_no"]:
            g["invoices"].add(vr["invoice_no"])
            inv_to_veh[vr["invoice_no"]] = vk
        mil = vr["mileage"]
        unit = vr["mileage_unit"] or "KM"
        if mil is not None and mil > 0 and vdt:
            g["odo_points"].append((vdt[:10], float(mil), unit))
            g["last_odo"] = float(mil)
            g["mileage_unit"] = unit
        if vr["model"]:
            g["model"] = vr["model"]
        if vr["segment"]:
            g["segment"] = vr["segment"]
        if vr["is_unbilled_walkaway"] == 1 and vdt and vdt[:4] == "2026":
            g["walkaway_2026"] = 1
            g["last_walkaway_dt"] = vdt[:10]

    # 2. Load auxiliary sources
    intel_map = {
        r["chassis_no"]: dict(r)
        for r in conn.execute("SELECT * FROM vehicle_item_intel").fetchall()
    }
    fs_map = {
        r["chassis_no"]: dict(r)
        for r in conn.execute("SELECT * FROM free_service_opp").fetchall()
    }
    tele_map = {
        r["chassis_no"]: dict(r)
        for r in conn.execute("SELECT * FROM telematics_unified").fetchall()
    }
    srm_map: dict[str, dict[str, Any]] = {}
    for sr in conn.execute(
        """
        SELECT * FROM srm_leads
        ORDER BY COALESCE(lead_gen_dt, cal_day, '') DESC, COALESCE(service_due_dt, '') DESC, srm_key DESC
        """
    ).fetchall():
        ch = sr["chassis_no"]
        if ch not in srm_map:
            srm_map[ch] = dict(sr)

    # 3. Ageing aggregation per sales invoice, customer code, and customer name
    age_by_sales: dict[str, float] = defaultdict(float)
    age_cust_stats: dict[str, dict[str, Any]] = {}
    age_6081_by_norm: dict[str, tuple[str, float]] = {}  # norm_name -> (latest_dt, sum_inr)

    for ar in conn.execute(
        "SELECT customer_code, customer_name, sales_invoice_no, invoice_date, plant, stream, is_retail, grand_total FROM ageing_invoices"
    ):
        gt = float(ar["grand_total"] or 0.0)
        if ar["sales_invoice_no"]:
            age_by_sales[ar["sales_invoice_no"]] += gt
        if ar["is_retail"] != 1:
            continue
        cn_raw = ar["customer_name"] or ""
        if cn_raw.upper() == VECV_OEM_CUSTOMER_EXACT:
            continue
        cc = ar["customer_code"] or normalize_customer_name(cn_raw)
        if not cc:
            continue
        if cc not in age_cust_stats:
            age_cust_stats[cc] = {
                "code": ar["customer_code"],
                "raw_name": cn_raw,
                "norm_name": normalize_customer_name(cn_raw),
                "ltv_6080": 0.0,
                "otc_6m": 0.0,
                "svc_6m": 0.0,
                "contai_6081": 0.0,
                "contai_last_dt": None,
                "contai_svc_last_dt": None,
            }
        st = age_cust_stats[cc]
        dt = ar["invoice_date"]
        if ar["plant"] == "6080":
            st["ltv_6080"] += gt
            if dt and snap_6m_ago and dt >= snap_6m_ago:
                if ar["stream"] == "04":
                    st["otc_6m"] += gt
                elif ar["stream"] == "05":
                    st["svc_6m"] += gt
        elif ar["plant"] == "6081":
            st["contai_6081"] += gt
            if dt and (st["contai_last_dt"] is None or dt > st["contai_last_dt"]):
                st["contai_last_dt"] = dt
            if ar["stream"] == "05" and dt and (st["contai_svc_last_dt"] is None or dt > st["contai_svc_last_dt"]):
                st["contai_svc_last_dt"] = dt

    # 4. Entity Resolution (Union-Find across all retail customer identifiers)
    # Build nodes keyed by normalized name (or SAP code) + link via shared chassis and shared phone
    all_veh_keys = set(gr_by_veh.keys()) | set(fs_map.keys()) | set(tele_map.keys()) | set(intel_map.keys()) | set(srm_map.keys())

    raw_nodes: dict[str, dict[str, Any]] = {}
    chassis_to_nodes: dict[str, set[str]] = defaultdict(set)
    phone_to_nodes: dict[str, set[str]] = defaultdict(set)
    sap_to_node: dict[str, str] = {}

    def register_node(node_id: str, raw_name: str, sap_code: str | None = None, chassis: str | None = None, phone: str | None = None) -> None:
        nn = normalize_customer_name(raw_name)
        if not nn or nn == VECV_OEM_CUSTOMER_EXACT:
            return
        if node_id not in raw_nodes:
            raw_nodes[node_id] = {
                "raw_names": set(),
                "norm_name": nn,
                "sap_codes": set(),
                "phones": set(),
                "chassis": set(),
            }
        nd = raw_nodes[node_id]
        nd["raw_names"].add(raw_name.strip())
        if sap_code:
            nd["sap_codes"].add(sap_code)
            sap_to_node[sap_code] = node_id
        if chassis:
            nd["chassis"].add(chassis)
            chassis_to_nodes[chassis].add(node_id)
        if phone:
            nd["phones"].add(phone)
            phone_to_nodes[phone].add(node_id)

    for cc, st in age_cust_stats.items():
        register_node(f"NORM|{st['norm_name']}", st["raw_name"], sap_code=st["code"])

    for vk in all_veh_keys:
        g = gr_by_veh.get(vk)
        it = intel_map.get(vk)
        fs = fs_map.get(vk)
        tm = tele_map.get(vk)
        srm = srm_map.get(vk)
        ph = (
            normalize_phone(fs["owner_phone"], active_bl) if fs and fs.get("owner_phone") else None
        ) or (
            normalize_phone(it["customer_phone"], active_bl) if it and it.get("customer_phone") else None
        ) or (
            normalize_phone(tm["owner_phone"], active_bl) if tm and tm.get("owner_phone") else None
        )
        if g and g["last_non_vecv_cust"]:
            nn = normalize_customer_name(g["last_non_vecv_cust"])
            register_node(f"NORM|{nn}", g["last_non_vecv_cust"], chassis=vk, phone=ph)
        if it and it.get("customer_name"):
            nn = normalize_customer_name(it["customer_name"])
            register_node(f"NORM|{nn}", it["customer_name"], sap_code=it.get("customer_code"), chassis=vk, phone=ph)
        if fs and fs.get("customer_name"):
            nn = normalize_customer_name(fs["customer_name"])
            register_node(f"NORM|{nn}", fs["customer_name"], chassis=vk, phone=ph)
        if tm and tm.get("customer_name") and not tm.get("is_b2b_quarantined"):
            nn = normalize_customer_name(tm["customer_name"])
            register_node(f"NORM|{nn}", tm["customer_name"], chassis=vk, phone=ph)

    uf = UnionFind(raw_nodes.keys())
    for nset in chassis_to_nodes.values():
        nlist = list(nset)
        for j in range(1, len(nlist)):
            # Only merge via chassis if at least one name overlaps or not OEM
            uf.union(nlist[0], nlist[j])
    for nset in phone_to_nodes.values():
        nlist = list(nset)
        if 1 < len(nlist) <= 6:  # Guard against generic dealer/staff numbers
            for j in range(1, len(nlist)):
                uf.union(nlist[0], nlist[j])

    # Name-prefix / high-similarity linking on blocked buckets (first 6 chars)
    prefix_buckets: dict[str, list[str]] = defaultdict(list)
    for nid, nd in raw_nodes.items():
        nn = nd["norm_name"]
        if len(nn) >= 6:
            prefix_buckets[nn[:6]].append(nid)

    borderline_candidates: list[tuple[str, str, str, str, float, str]] = []
    for nids in prefix_buckets.values():
        if len(nids) < 2 or len(nids) > 40:
            continue
        for i in range(len(nids)):
            for j in range(i + 1, len(nids)):
                a, b = nids[i], nids[j]
                if uf.find(a) == uf.find(b):
                    continue
                sim = name_similarity(raw_nodes[a]["norm_name"], raw_nodes[b]["norm_name"])
                if sim >= 0.92:
                    uf.union(a, b)
                elif 0.82 <= sim < 0.92:
                    borderline_candidates.append((
                        a,
                        sorted(raw_nodes[a]["raw_names"])[0],
                        b,
                        sorted(raw_nodes[b]["raw_names"])[0],
                        round(sim, 3),
                        "Name Similarity",
                    ))

    # Respect previously approved merges in entity_merge_candidates
    for row in conn.execute("SELECT cust_id_a, cust_id_b FROM entity_merge_candidates WHERE status='approved'").fetchall():
        if row["cust_id_a"] in uf.parent and row["cust_id_b"] in uf.parent:
            uf.union(row["cust_id_a"], row["cust_id_b"])

    if borderline_candidates:
        conn.executemany(
            """
            INSERT OR IGNORE INTO entity_merge_candidates(cust_id_a, name_a, cust_id_b, name_b, similarity, shared_signal, status)
            VALUES (?, ?, ?, ?, ?, ?, 'pending')
            """,
            borderline_candidates[:250],
        )

    # Aggregate clusters into customers_master
    clusters: dict[str, dict[str, Any]] = {}
    node_to_cid: dict[str, str] = {}
    for nid, nd in raw_nodes.items():
        root = uf.find(nid)
        cid = f"CUST_{abs(hash(root)) % 10**9:09d}" if not root.startswith("NORM|") else root
        # Deterministic canonical ID from root string
        cid = root
        node_to_cid[nid] = cid
        if cid not in clusters:
            clusters[cid] = {
                "display_names": set(),
                "norm_name": nd["norm_name"],
                "sap_codes": set(),
                "phones": set(),
                "vehicles": set(),
                "active_6080": set(),
                "ltv_6080": 0.0,
                "otc_6m": 0.0,
                "svc_6m": 0.0,
                "contai_6081": 0.0,
                "contai_last_dt": None,
                "contai_svc_last_dt": None,
            }
        cl = clusters[cid]
        cl["display_names"].update(nd["raw_names"])
        cl["sap_codes"].update(nd["sap_codes"])
        cl["phones"].update(nd["phones"])
        if len(nd["norm_name"]) > len(cl["norm_name"]):
            cl["norm_name"] = nd["norm_name"]

    for cc, st in age_cust_stats.items():
        nid = f"NORM|{st['norm_name']}"
        cid = node_to_cid.get(nid)
        if not cid and st["code"] and st["code"] in sap_to_node:
            cid = node_to_cid.get(sap_to_node[st["code"]])
        if cid and cid in clusters:
            cl = clusters[cid]
            cl["ltv_6080"] += st["ltv_6080"]
            cl["otc_6m"] += st["otc_6m"]
            cl["svc_6m"] += st["svc_6m"]
            cl["contai_6081"] += st["contai_6081"]
            if st["contai_last_dt"] and (cl["contai_last_dt"] is None or st["contai_last_dt"] > cl["contai_last_dt"]):
                cl["contai_last_dt"] = st["contai_last_dt"]
            if st["contai_svc_last_dt"] and (cl["contai_svc_last_dt"] is None or st["contai_svc_last_dt"] > cl["contai_svc_last_dt"]):
                cl["contai_svc_last_dt"] = st["contai_svc_last_dt"]

    # Map every customer name to cid
    def get_cid(raw_name: str | None) -> str | None:
        nn = normalize_customer_name(raw_name)
        if not nn:
            return None
        return node_to_cid.get(f"NORM|{nn}")

    # Load latest disposition per veh_key
    latest_disp: dict[str, dict[str, Any]] = {}
    for dr in conn.execute(
        "SELECT veh_key, call_date, outcome, callback_date FROM cre_outreach_log ORDER BY call_date DESC, id DESC"
    ).fetchall():
        if dr["veh_key"] not in latest_disp:
            latest_disp[dr["veh_key"]] = dict(dr)

    # 5. Build golden record for every vehicle
    vehicle_rows: list[tuple[Any, ...]] = []
    # Pre-count fleet size by cid
    cid_veh_counts: dict[str, int] = defaultdict(int)
    veh_cid_map: dict[str, str | None] = {}

    for vk in all_veh_keys:
        g = gr_by_veh.get(vk)
        it = intel_map.get(vk)
        fs = fs_map.get(vk)
        tm = tele_map.get(vk)
        srm = srm_map.get(vk)

        cname = None
        if g and g["last_non_vecv_cust"]:
            cname = g["last_non_vecv_cust"]
        elif it and it.get("customer_name") and it["customer_name"].upper() != VECV_OEM_CUSTOMER_EXACT:
            cname = it["customer_name"]
        elif fs and fs.get("customer_name"):
            cname = fs["customer_name"]
        elif tm and tm.get("customer_name"):
            cname = tm["customer_name"]
        elif g and g["last_raw_cust"]:
            cname = g["last_raw_cust"]

        cid = get_cid(cname)
        veh_cid_map[vk] = cid
        if cid:
            cid_veh_counts[cid] += 1
            if cid in clusters:
                clusters[cid]["vehicles"].add(vk)
                if g:
                    clusters[cid]["active_6080"].add(vk)

    for vk in sorted(all_veh_keys):
        g = gr_by_veh.get(vk)
        it = intel_map.get(vk)
        fs = fs_map.get(vk)
        tm = tele_map.get(vk)
        srm = srm_map.get(vk)

        chassis_no = (g["chassis_no"] if g else None) or vk
        reg_no = (g["reg_no"] if g else None) or (fs["reg_no"] if fs else None) or (tm["reg_no"] if tm else None) or (srm["reg_no"] if srm else None)
        model = (g["model"] if g else None) or (tm["mpg_model"] if tm else None) or (it["model_desc"] if it else None) or (srm["model"] if srm else None) or ""
        segment = (g["segment"] if g else None) or (tm["division"] if tm else None) or ""
        fuel_type = (tm["fuel_type"] if tm else None) or ("CNG" if "CNG" in model.upper() else "DIESEL")
        mileage_unit = (g["mileage_unit"] if g else None) or "KM"

        is_6080 = 1 if g is not None else 0
        is_vecv_oem = 1 if (g and (g["last_raw_cust"] or "").upper() == VECV_OEM_CUSTOMER_EXACT) else 0
        is_b2b_q = 1 if (tm and tm.get("is_b2b_quarantined") == 1 and not is_6080) else 0
        if tm and is_b2b_garage_name(tm.get("customer_name")) and not is_6080:
            is_b2b_q = 1

        # Customer display name & cid
        cname = None
        if g and g["last_non_vecv_cust"]:
            cname = g["last_non_vecv_cust"]
        elif it and it.get("customer_name") and it["customer_name"].upper() != VECV_OEM_CUSTOMER_EXACT:
            cname = it["customer_name"]
        elif fs and fs.get("customer_name"):
            cname = fs["customer_name"]
        elif tm and tm.get("customer_name"):
            cname = tm["customer_name"]
        elif g and g["last_raw_cust"]:
            cname = g["last_raw_cust"]
        cname = cname or "UNKNOWN"

        cid = veh_cid_map.get(vk)
        cl = clusters.get(cid) if cid else None

        # Phone resolution with active blacklist + strict owner-wins
        owner_phone = None
        phone_source = None
        if fs and fs.get("owner_phone"):
            p = normalize_phone(fs["owner_phone"], active_bl)
            if p:
                owner_phone, phone_source = p, "FreeService"
        if not owner_phone and it and it.get("customer_phone"):
            p = normalize_phone(it["customer_phone"], active_bl)
            if p:
                owner_phone, phone_source = p, "ItemReport"
        if not owner_phone and tm and tm.get("owner_phone"):
            p = normalize_phone(tm["owner_phone"], active_bl)
            if p:
                owner_phone, phone_source = p, "Telematics"

        driver_phone = None
        if g and g.get("driver_phone"):
            p = normalize_phone(g["driver_phone"], active_bl)
            if p and p != owner_phone:
                driver_phone = p
        if not driver_phone and tm and tm.get("driver_phone"):
            p = normalize_phone(tm["driver_phone"], active_bl)
            if p and p != owner_phone:
                driver_phone = p

        # Platform & OBD stage
        platform = classify_platform(model, segment, fuel_type, mileage_unit)
        ceb = 1 if is_cng_ev_bus(model, segment, fuel_type) else 0
        install_dt = (fs["vehicle_invoice_date"] if fs and fs.get("vehicle_invoice_date") else None) or (it["install_dt"] if it and it.get("install_dt") else None)
        obd_stage, vin_yr = decode_vin_obd(chassis_no, install_dt)
        if not install_dt and vin_yr:
            install_dt = f"{vin_yr}-06-15"

        # Velocity (km/day) from odometer progression
        odo_pts: list[tuple[str, float, str]] = list(g["odo_points"]) if g else []
        if it and it.get("last_jc_dt") and it.get("last_jc_odo"):
            odo_pts.append((it["last_jc_dt"], float(it["last_jc_odo"]), "KM"))
        if fs and fs.get("mileage") and fs.get("fs1_date"):
            odo_pts.append((fs["fs1_date"], float(fs["mileage"]), "KM"))

        km_pts = sorted([(d, o) for d, o, u in odo_pts if u != "H" and o > 0], key=lambda x: x[0])
        hr_pts = sorted([(d, o) for d, o, u in odo_pts if u == "H" and o > 0], key=lambda x: x[0])

        seg_key = segment if segment in SEGMENT_MEDIAN_KM_DAY else ("BUS" if ceb and "BUS" in model.upper() else ("HD" if "HD" in platform else "LMD"))
        km_per_day = SEGMENT_MEDIAN_KM_DAY.get(seg_key, 120.0)
        if len(km_pts) >= 2:
            d0, o0 = km_pts[0]
            d1, o1 = km_pts[-1]
            span = _days_between(d0, d1)
            if span and span >= 20 and o1 > o0:
                calc = (o1 - o0) / span
                if 30 <= calc <= 600:
                    km_per_day = round(max(40.0, min(500.0, calc)), 1)
        elif install_dt and km_pts:
            d1, o1 = km_pts[-1]
            span = _days_between(install_dt, d1)
            if span and span >= 30 and o1 > 0:
                calc = o1 / span
                if 30 <= calc <= 600:
                    km_per_day = round(max(40.0, min(500.0, calc)), 1)

        # Last visit, last PM (newer of Item Report PM/FS/Oil-Change vs Gate Register PM/FS), last odometer
        last_6080_dt = g["last_visit_dt"] if g else None
        it_pm_dt = it["last_pm_dt"] if it else None
        gr_pm_dt = g["last_pm_visit_dt"] if g else None
        if it_pm_dt and gr_pm_dt:
            if gr_pm_dt > it_pm_dt:
                last_pm_dt = gr_pm_dt
                last_pm_odo = g["last_pm_visit_odo"] or (it["last_pm_odo"] if it else None)
            else:
                last_pm_dt = it_pm_dt
                last_pm_odo = (it["last_pm_odo"] if it else None) or g["last_pm_visit_odo"]
        elif it_pm_dt:
            last_pm_dt = it_pm_dt
            last_pm_odo = it["last_pm_odo"]
        elif gr_pm_dt:
            last_pm_dt = gr_pm_dt
            last_pm_odo = g["last_pm_visit_odo"]
        else:
            last_pm_dt = last_6080_dt
            last_pm_odo = g["last_odo"] if g else None

        if last_pm_odo is None and g:
            last_pm_odo = g["last_odo"]
        srm_last_svc_dt = srm.get("last_service_dt") if srm else None
        srm_last_svc_km = srm.get("last_service_km") if srm else None
        last_odo = max(
            [x for x in [
                g["last_odo"] if g else None,
                it["last_jc_odo"] if it else None,
                fs["mileage"] if fs else None,
                srm_last_svc_km,
            ] if x is not None and x > 0],
            default=None,
        )
        # Prefer newer Pan-India SRM service date as last_odo_dt anchor without altering last_6080_visit_dt
        last_odo_dt = last_6080_dt or (it["last_jc_dt"] if it else None) or (fs["fs1_date"] if fs else None) or install_dt
        if srm_last_svc_dt and (not last_odo_dt or srm_last_svc_dt > last_odo_dt):
            last_odo_dt = srm_last_svc_dt

        days_since_last = _days_between(last_6080_dt, SNAPSHOT_DATE) if last_6080_dt else None
        effective_last_active_dt = max(
            [d for d in [last_6080_dt, srm_last_svc_dt] if d],
            default=None,
        )
        effective_days_since = _days_between(effective_last_active_dt, SNAPSHOT_DATE) if effective_last_active_dt else None
        days_since_pm = _days_between(last_pm_dt, SNAPSHOT_DATE) if last_pm_dt else effective_days_since

        # Projected odometer as of SNAPSHOT_DATE
        projected_odo = last_odo
        if last_odo is not None and last_odo_dt:
            d_el = max(0, _days_between(last_odo_dt, SNAPSHOT_DATE) or 0)
            if mileage_unit == "H":
                hrs_day = 6.0
                if len(hr_pts) >= 2:
                    sp = _days_between(hr_pts[0][0], hr_pts[-1][0])
                    if sp and sp >= 20 and hr_pts[-1][1] > hr_pts[0][1]:
                        hrs_day = max(2.0, min(14.0, (hr_pts[-1][1] - hr_pts[0][1]) / sp))
                projected_odo = round(last_odo + d_el * hrs_day, 0)
            else:
                projected_odo = round(last_odo + d_el * km_per_day, 0)
        elif install_dt:
            d_el = max(0, _days_between(install_dt, SNAPSHOT_DATE) or 0)
            projected_odo = round(d_el * km_per_day, 0)

        # PM cycle ratio & status
        pm_cnt = it["pm_count"] if it else 0
        pm_int_km = get_pm_interval_km(platform, obd_stage, pm_cnt)
        if mileage_unit == "H":
            spec = PLATFORM_SPECS.get(platform, PLATFORM_SPECS["LMD_TIPPER"])
            pm_hrs = spec.get("pm_hours") or 1000
            expected_pm_days = min(365.0, max(90.0, pm_hrs / 6.0))
        else:
            expected_pm_days = max(60.0, min(450.0, pm_int_km / km_per_day))

        pm_cycle_ratio = None
        pm_status = "Unknown"
        predicted_next_pm_dt = None
        if days_since_pm is not None:
            pm_cycle_ratio = round(days_since_pm / expected_pm_days, 2)
            if effective_days_since is not None and effective_days_since > 730:
                pm_status = "Dormant (>2yr)"
            elif days_since_pm <= 90 or pm_cycle_ratio < 0.75:
                pm_status = "Healthy / Not Due Yet"
            elif pm_cycle_ratio <= 1.15:
                pm_status = "PM Due Window"
            elif pm_cycle_ratio <= 1.75 or (effective_days_since is not None and effective_days_since <= 180):
                pm_status = "Overdue / Slipping"
            else:
                pm_status = "Truly Churned (<2yr)"

            if pm_status == "Dormant (>2yr)":
                predicted_next_pm_dt = None
            elif last_pm_odo and projected_odo and mileage_unit != "H":
                next_pm_km = last_pm_odo + pm_int_km
                km_rem = next_pm_km - projected_odo
                if km_rem > 0:
                    predicted_next_pm_dt = _add_days(SNAPSHOT_DATE, min(450.0, km_rem / max(40.0, km_per_day)))
                else:
                    predicted_next_pm_dt = SNAPSHOT_DATE
            else:
                raw_dt = _add_days(last_pm_dt, expected_pm_days)
                predicted_next_pm_dt = SNAPSHOT_DATE if (raw_dt and raw_dt < SNAPSHOT_DATE) else raw_dt
        elif fs and fs.get("mileage"):
            # Telematics/FS vehicle without 6080 visit
            predicted_next_pm_dt = _add_days(SNAPSHOT_DATE, max(0, (pm_int_km - (fs["mileage"] % pm_int_km)) / km_per_day))

        # Major Overhaul trigger (±10,000 km of Major milestone & not recently done)
        major_due = 0
        major_items_list: list[str] = []
        major_est_inr = 0.0
        major_int_km = get_major_interval_km(platform, obd_stage)
        if projected_odo is not None and mileage_unit != "H" and (days_since_last is None or days_since_last <= 540):
            # Distance to nearest multiple of major_int_km (>= major_int_km)
            next_mult = max(major_int_km, round(projected_odo / major_int_km) * major_int_km)
            if abs(projected_odo - next_mult) <= 10000 or (projected_odo >= major_int_km and (it is None or not it.get("last_tm_oil_odo"))):
                missing_items = []
                if it is None or not it.get("last_tm_oil_odo") or (projected_odo - it["last_tm_oil_odo"]) >= major_int_km * 0.85:
                    missing_items.append("T/M Oil")
                if it is None or not it.get("last_diff_oil_odo") or (projected_odo - it["last_diff_oil_odo"]) >= major_int_km * 0.85:
                    missing_items.append("Diff Oil")
                if it is None or not it.get("last_hub_odo") or (projected_odo - it["last_hub_odo"]) >= major_int_km * 0.85:
                    missing_items.append("Hub Grease")
                if missing_items:
                    major_due = 1
                    major_items_list = missing_items
                    spec = PLATFORM_SPECS.get(platform, PLATFORM_SPECS["LD_DIESEL"])
                    major_est_inr = float(spec["default_major_est_inr"])
        elif mileage_unit == "H" and projected_odo is not None:
            spec = PLATFORM_SPECS.get(platform, PLATFORM_SPECS["LMD_TIPPER"])
            m_hrs = spec.get("major_hours") or 2500
            if projected_odo >= m_hrs * 0.85 and (days_since_last is None or days_since_last <= 540):
                major_due = 1
                major_items_list = ["T/M Oil", "Diff Oil", "Hub Grease", "Hydraulic/Tipping Oil"]
                major_est_inr = float(spec["default_major_est_inr"])

        # Predictable Next Free Service (FS-1 / FS-2 / FS-3)
        next_fs_stage = None
        next_fs_target_km = None
        predicted_next_fs_dt = None
        fs_source = None
        fs_last_dealer = (fs["last_visited_dealer"] if fs else None) or (tm["last_visited_dealer_name"] if tm else None)

        fs_targets = get_fs_targets(platform, obd_stage, model)
        if fs_targets and install_dt:
            age_days = _days_between(install_dt, SNAPSHOT_DATE) or 9999
            if age_days <= 900:  # Only vehicles within plausible FS coupon lifecycle (~2.5 yrs)
                fs1_done = bool((fs and fs.get("fs1_date")) or (it and it.get("fs1_dt")))
                fs2_done = bool((fs and fs.get("fs2_date")) or (it and it.get("fs2_dt")))
                fs3_done = bool((fs and fs.get("fs3_date")) or (it and it.get("fs3_dt")))
                # Highest-Redeemed-Stage rule: if FS-2 is already redeemed, FS-1 is implicitly past
                if fs3_done:
                    start_idx = len(fs_targets)
                elif fs2_done:
                    start_idx = 2
                elif fs1_done:
                    start_idx = 1
                else:
                    start_idx = 0

                cur_odo = projected_odo or 0.0
                for s_idx in range(start_idx, len(fs_targets)):
                    target_km = float(fs_targets[s_idx])
                    # VECV Grace Window guard: skip coupons already lapsed (>15,000 km past target)
                    if cur_odo > target_km + 15000.0:
                        continue
                    next_fs_stage = f"FS-{s_idx + 1}"
                    next_fs_target_km = target_km
                    fs_source = "FreeServiceSheet" if fs else ("ItemReport" if it else "ScheduleProjection")
                    km_rem = max(0.0, next_fs_target_km - cur_odo)
                    days_rem = km_rem / max(40.0, km_per_day)
                    predicted_next_fs_dt = _add_days(SNAPSHOT_DATE, min(365.0, days_rem))
                    break

        # Warranty Cliff (Months 24, 36, 48 -> 60-day pre-expiry window)
        warranty_cliff_dt = None
        warranty_cliff_days = None
        warranty_type = None
        if install_dt:
            spec = PLATFORM_SPECS.get(platform, PLATFORM_SPECS["LD_DIESEL"])
            for w_m, w_lbl in [(spec["veh_warranty_months"], "Vehicle Warranty"), (spec["eng_tm_warranty_months"], "Engine+T/M Warranty")]:
                exp_dt = _add_months(install_dt, w_m)
                d_to_exp = _days_between(SNAPSHOT_DATE, exp_dt)
                if d_to_exp is not None and -15 <= d_to_exp <= 60:
                    warranty_cliff_dt = exp_dt
                    warranty_cliff_days = d_to_exp
                    warranty_type = w_lbl
                    break

        # LTV & Financials (6080 invoice match -> Item Report -> Cluster share)
        ltv_6080 = 0.0
        if g and g["invoices"]:
            ltv_6080 = sum(age_by_sales.get(inv, 0.0) for inv in g["invoices"])
        if it and it["item_total_rev"] > ltv_6080:
            ltv_6080 = it["item_total_rev"]
        otc_6m = cl["otc_6m"] if cl else 0.0
        svc_6m = cl["svc_6m"] if cl else 0.0
        # Require meaningful >= Rs.5,000 6m OTC spares spend and 0 bay service spend to flag P2 leakage
        is_parts_leakage = 1 if (cl and otc_6m >= 5000.0 and svc_6m <= 0 and not is_vecv_oem) else 0

        # Chronological Competitor Defection Guard (Section 4.6 & Assertion #7 + Noise Filter)
        is_6081_defector = 0
        comp_dealer = None
        comp_dt = None
        if is_6080 and not is_vecv_oem and cl and last_6080_dt:
            if cl["contai_svc_last_dt"] and cl["contai_svc_last_dt"] > last_6080_dt:
                is_6081_defector = 1
                comp_dealer = "6081 (Contai Service)"
                comp_dt = cl["contai_svc_last_dt"]
            elif cl["contai_last_dt"] and cl["contai_last_dt"] > last_6080_dt and cl["contai_6081"] >= 5000.0:
                is_6081_defector = 1
                comp_dealer = "6081 (Contai)"
                comp_dt = cl["contai_last_dt"]
        if is_6080 and not is_vecv_oem and tm and tm.get("last_visited_gate_dt") and last_6080_dt:
            tdt = tm["last_visited_gate_dt"][:10]
            tcode = tm.get("last_visited_dealer_code") or ""
            if tcode in ("6081", "6100") and tdt > last_6080_dt:
                is_6081_defector = 1
                comp_dealer = f"{tcode} ({tm.get('last_visited_dealer_name') or 'Competitor'})"
                comp_dt = tdt

        days_25km = tm["total_days_25km_1y"] if tm else 0
        inst_25km = tm["total_instances_1y"] if tm else 0
        hav_km = tm["haversine_km"] if tm else None

        # Active Ghost: 6080 retail vehicle silent >90 days but seen in 25km telematics >= 5 days
        is_active_ghost = 1 if (is_6080 and not is_vecv_oem and (days_since_last or 0) > 90 and days_25km >= 5) else 0

        is_local = 1 if is_local_medinipur_rto(reg_no) else 0
        walkaway_2026 = g["walkaway_2026"] if g else 0
        last_walkaway_dt = g["last_walkaway_dt"] if g else None

        # Estimated Ticket INR (allocate fleet OTC spend per active fleet truck to avoid multi-truck inflation)
        base_tkt = (it["avg_jc_ticket"] if it and it["avg_jc_ticket"] > 0 else PLATFORM_SPECS.get(platform, PLATFORM_SPECS["LD_DIESEL"])["default_pm_est_inr"])
        fleet_trucks = max(1, len(cl["active_6080"]) if cl and cl["active_6080"] else (len(cl["vehicles"]) if cl and cl["vehicles"] else 1))
        if major_due:
            est_ticket = max(base_tkt, major_est_inr)
        elif is_parts_leakage:
            per_truck_otc = otc_6m / fleet_trucks
            est_ticket = max(base_tkt, min(45000.0, per_truck_otc * 0.35))
        else:
            est_ticket = base_tkt

        # 5-Bucket Priority Assignment (P1-P5)
        priority_bucket = None
        rank_score = 0.0
        action_reason = ""
        rec_tpl = "T8" if ceb else "T1"

        if not is_vecv_oem and not is_b2b_q:
            if is_active_ghost or is_6081_defector:
                priority_bucket = "P1"
                rank_score = max(1000.0, ltv_6080) * max(1, days_25km)
                action_reason = f"{'Contai 6081 Defector' if is_6081_defector else 'Active Ghost'} ({days_25km}d in 25km)"
                rec_tpl = "T8" if ceb else "T4"
            elif is_parts_leakage:
                priority_bucket = "P2"
                rank_score = otc_6m
                action_reason = f"Parts-Only Leakage (Rs.{otc_6m:,.0f} 6m OTC spares, 0 bay visits)"
                rec_tpl = "T8" if ceb else "T2"
            elif is_6080 and (
                pm_status in ("PM Due Window", "Overdue / Slipping")
                or major_due
                or walkaway_2026
                or warranty_cliff_days is not None
            ):
                priority_bucket = "P3"
                rank_score = (major_due * 60000.0) + (walkaway_2026 * 25000.0) + (50000.0 if warranty_cliff_days is not None else 0.0) + ltv_6080
                reasons = []
                if major_due:
                    reasons.append(f"Major Overhaul ({', '.join(major_items_list[:2])})")
                if pm_status in ("PM Due Window", "Overdue / Slipping"):
                    reasons.append(f"{pm_status} (ratio {pm_cycle_ratio})")
                if walkaway_2026:
                    reasons.append("2026 Unbilled T0 Walk-Away")
                if warranty_cliff_days is not None:
                    reasons.append(f"Warranty Cliff ({warranty_cliff_days}d)")
                action_reason = " + ".join(reasons)
                if not ceb:
                    if walkaway_2026 and pm_status not in ("PM Due Window", "Overdue / Slipping"):
                        rec_tpl = "T6"
                    elif warranty_cliff_days is not None:
                        rec_tpl = "T7"
                    else:
                        rec_tpl = "T1"
            elif (fs is not None or next_fs_stage is not None) and not is_6080 and (is_local or days_25km > 0):
                priority_bucket = "P4"
                coupon_w = 1.5 if next_fs_stage == "FS-1" else (1.2 if next_fs_stage == "FS-2" else 1.0)
                rank_score = max(1, days_25km) * 100.0 * coupon_w + (500.0 if is_local else 0.0)
                action_reason = f"Net-New {next_fs_stage or 'FS'} Opportunity ({'Local Medinipur' if is_local else f'{days_25km}d 25km'})"
                rec_tpl = "T8" if ceb else "T3"
            elif not is_6080 and days_25km > 0:
                priority_bucket = "P5"
                fsize = cid_veh_counts.get(cid, 1) if cid else 1
                rank_score = float(days_25km * fsize)
                action_reason = f"25km Corridor Conquest ({days_25km}d/yr, {fsize} truck fleet)"
                rec_tpl = "T8" if ceb else "T4"

            # Promote open actionable 6080 VECV SRM leads that had no bucket
            if priority_bucket is None and srm and is_6080:
                srm_st = srm.get("lead_status") or ""
                srm_open = (
                    (srm.get("booking_taken") == 1 and srm.get("converted") != 1)
                    or (srm_st not in ("", "No Service", "SYSTEM REMOVED", "Booking Confirmed") and srm.get("converted") != 1)
                )
                if srm_open:
                    if srm.get("lost_customer") == 1:
                        priority_bucket = "P1"
                        rank_score = max(1500.0, ltv_6080)
                        action_reason = f"SRM Lost Customer Win-Back ({srm_st or 'Open'})"
                        rec_tpl = "T8" if ceb else "T4"
                    else:
                        priority_bucket = "P3"
                        rank_score = max(1000.0, ltv_6080)
                        action_reason = (
                            f"SRM Booked No-Show ({srm.get('booking_id') or 'Pending'})"
                            if (srm.get("booking_taken") == 1 and srm.get("converted") != 1)
                            else f"SRM Open Lead ({srm_st})"
                        )
                        rec_tpl = "T8" if ceb else "T1"

        # Composite Revenue-at-Risk Score (0-100)
        rar = 0.0
        if priority_bucket:
            rar += {"P1": 40, "P2": 32, "P3": 28, "P4": 22, "P5": 15}[priority_bucket]
            rar += min(25.0, ltv_6080 / 15000.0)
            rar += min(20.0, days_25km * 0.6)
            if major_due:
                rar += 10.0
            if g and (g["last_t4_t1_hours"] or 0) > 48:
                rar += 5.0
            rar = round(min(100.0, rar), 1)

        disp = latest_disp.get(vk, {})
        vehicle_rows.append((
            vk,
            chassis_no,
            reg_no,
            model or None,
            segment or None,
            fuel_type,
            platform,
            obd_stage,
            ceb,
            is_6080,
            is_vecv_oem,
            is_b2b_q,
            cid,
            cname,
            owner_phone,
            driver_phone,
            phone_source,
            install_dt,
            last_6080_dt,
            g["last_jc_type"] if g else None,
            g["visits_count"] if g else 0,
            last_pm_dt,
            last_pm_odo,
            last_odo,
            mileage_unit,
            km_per_day,
            projected_odo,
            days_since_last,
            round(expected_pm_days, 1),
            pm_cycle_ratio,
            pm_status,
            predicted_next_pm_dt,
            major_due,
            ", ".join(major_items_list) if major_items_list else None,
            round(major_est_inr, 2),
            next_fs_stage,
            next_fs_target_km,
            predicted_next_fs_dt,
            fs_source,
            fs_last_dealer,
            warranty_cliff_dt,
            warranty_cliff_days,
            warranty_type,
            round(ltv_6080, 2),
            round(otc_6m, 2),
            is_parts_leakage,
            is_6081_defector,
            comp_dealer,
            comp_dt,
            is_active_ghost,
            walkaway_2026,
            last_walkaway_dt,
            g["last_t4_t1_hours"] if g else None,
            it["breakdowns_90d"] if it else 0,
            is_local,
            days_25km,
            inst_25km,
            hav_km,
            priority_bucket,
            round(rank_score, 2),
            rar,
            round(est_ticket, 2),
            rec_tpl,
            action_reason,
            disp.get("call_date"),
            disp.get("outcome"),
            disp.get("callback_date"),
            srm.get("lead_status") if srm else None,
            srm.get("last_call_status") if srm else None,
            srm.get("process_type") if srm else None,
            srm.get("service_due_dt") if srm else None,
            srm.get("booking_id") if srm else None,
            int(srm.get("booking_taken") or 0) if srm else 0,
            int(srm.get("converted") or 0) if srm else 0,
            int(srm.get("lost_customer") or 0) if srm else 0,
            srm.get("telematics_enabled") if srm else None,
            srm_last_svc_dt,
            srm_last_svc_km,
        ))

    conn.executemany(
        """
        INSERT INTO vehicles_master (
            veh_key, chassis_no, reg_no, model, segment, fuel_type, platform, obd_stage,
            is_cng_ev_bus, is_6080_vehicle, is_vecv_oem, is_b2b_quarantined,
            canonical_customer_id, customer_name, owner_phone, driver_phone, phone_source,
            install_dt, last_6080_visit_dt, last_6080_jc_type, visits_6080,
            last_pm_dt, last_pm_odo, last_odo, mileage_unit, km_per_day, projected_odo,
            days_since_last_visit, expected_pm_days, pm_cycle_ratio, pm_status, predicted_next_pm_dt,
            major_overhaul_due, major_overhaul_items, major_overhaul_est_inr,
            next_fs_stage, next_fs_target_km, predicted_next_fs_dt, fs_source, fs_last_dealer,
            warranty_cliff_dt, warranty_cliff_days, warranty_type,
            ltv_6080_inr, otc_parts_6m_inr, is_parts_only_leakage,
            is_6081_defector, competitor_dealer, competitor_visit_dt,
            is_active_ghost, is_unbilled_walkaway_2026, last_t0_walkaway_dt,
            last_t4_t1_hours, breakdowns_90d, is_local_medinipur,
            days_25km_1y, instances_25km_1y, haversine_km,
            priority_bucket, priority_rank_score, revenue_at_risk_score, est_ticket_inr,
            recommended_template, action_reason, last_call_date, last_disposition, last_callback_date,
            srm_lead_status, srm_last_call_status, srm_process_type, srm_service_due_dt,
            srm_booking_id, srm_booking_taken, srm_converted, srm_lost_customer,
            srm_telematics_enabled, srm_last_service_dt, srm_last_service_km
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?
        )
        """,
        vehicle_rows,
    )

    # Persist customers_master
    cust_rows = []
    for cid, cl in clusters.items():
        if not cl["vehicles"]:
            continue
        disp_name = max(cl["display_names"], key=len) if cl["display_names"] else cl["norm_name"]
        primary_ph = sorted(cl["phones"] - active_bl)[0] if (cl["phones"] - active_bl) else None
        has_6081 = 1 if cl["contai_6081"] > 0 else 0
        is_pl = 1 if (cl["otc_6m"] > 0 and cl["svc_6m"] <= 0) else 0
        health = 100.0
        if has_6081:
            health -= 35.0
        if is_pl:
            health -= 25.0
        cust_rows.append((
            cid,
            disp_name,
            cl["norm_name"],
            ", ".join(sorted(cl["sap_codes"])[:10]),
            " | ".join(sorted(cl["display_names"])[:6]),
            len(cl["vehicles"]),
            len(cl["active_6080"]),
            round(cl["ltv_6080"], 2),
            round(cl["otc_6m"], 2),
            round(cl["svc_6m"], 2),
            round(cl["contai_6081"], 2),
            has_6081,
            is_pl,
            primary_ph,
            round(max(10.0, health), 1),
        ))

    conn.executemany(
        """
        INSERT INTO customers_master (
            canonical_customer_id, display_name, norm_name, sap_codes, raw_names,
            vehicle_count, active_6080_vehicles, ltv_6080_inr, otc_parts_6m_inr,
            service_6m_inr, contai_6081_inr, has_6081_defection, is_parts_only_leakage,
            primary_phone, fleet_health_score
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        cust_rows,
    )

    # 6. Automatic Closed-Loop Conversion Attribution (45-day window)
    _run_closed_loop_attribution(conn, jc_to_veh, age_by_sales)

    retail_6080 = conn.execute("SELECT COUNT(*) FROM vehicles_master WHERE is_6080_vehicle=1 AND is_vecv_oem=0").fetchone()[0]
    vecv_6080 = conn.execute("SELECT COUNT(*) FROM vehicles_master WHERE is_6080_vehicle=1 AND is_vecv_oem=1").fetchone()[0]
    return {
        "total_vehicles": len(vehicle_rows),
        "retail_6080": retail_6080,
        "vecv_oem_6080": vecv_6080,
        "customers_master": len(cust_rows),
    }


def _run_closed_loop_attribution(
    conn: sqlite3.Connection,
    jc_to_veh: dict[str, tuple[str, str, str | None]],
    age_by_sales: dict[str, float],
) -> int:
    """Automatically mark contacted vehicles that reappear with a billed JC within 45 days."""
    open_calls = conn.execute(
        "SELECT id, veh_key, chassis_no, call_date FROM cre_outreach_log WHERE verified_conversion_jc_no IS NULL"
    ).fetchall()
    if not open_calls:
        return 0

    # Group billed visits by veh_key
    billed_by_veh: dict[str, list[tuple[str, str, str | None]]] = defaultdict(list)
    for jc, (vk, vdt, inv_no) in jc_to_veh.items():
        billed_by_veh[vk].append((vdt, jc, inv_no))
    for vk in billed_by_veh:
        billed_by_veh[vk].sort()

    updates = []
    for call in open_calls:
        vk = call["veh_key"]
        cdate = call["call_date"]
        cutoff = _add_days(cdate, 45)
        for vdt, jc, inv_no in billed_by_veh.get(vk, []):
            if cdate <= vdt <= (cutoff or vdt):
                rev = age_by_sales.get(inv_no or "", 0.0)
                if rev <= 0:
                    r_item = conn.execute(
                        "SELECT COALESCE(SUM(net_val_wo_tax + total_tax), 0) FROM item_lines WHERE jc_no = ? AND is_valid_revenue = 1",
                        (jc,),
                    ).fetchone()
                    rev = float(r_item[0] or 0.0)
                updates.append((jc, vdt, round(rev, 2), call["id"]))
                break

    if updates:
        conn.executemany(
            """
            UPDATE cre_outreach_log
            SET verified_conversion_jc_no = ?, verified_conversion_dt = ?, recovered_revenue_inr = ?
            WHERE id = ?
            """,
            updates,
        )
    return len(updates)


def refresh_after_blacklist_change(conn: sqlite3.Connection) -> dict[str, int]:
    """Fast refresh (<150ms) of phones in vehicles_master & customers_master after blacklist edit."""
    active_bl = _get_active_blacklist(conn)
    fs_phones = {
        r["chassis_no"]: r["owner_phone"]
        for r in conn.execute("SELECT chassis_no, owner_phone FROM free_service_opp WHERE owner_phone IS NOT NULL").fetchall()
    }
    it_phones = {
        r["chassis_no"]: r["customer_phone"]
        for r in conn.execute("SELECT chassis_no, customer_phone FROM vehicle_item_intel WHERE customer_phone IS NOT NULL").fetchall()
    }
    tm_phones = {
        r["chassis_no"]: (r["owner_phone"], r["driver_phone"])
        for r in conn.execute("SELECT chassis_no, owner_phone, driver_phone FROM telematics_unified").fetchall()
    }
    gr_driver_phones: dict[str, str] = {}
    for vr in conn.execute(
        "SELECT veh_key, driver_phone FROM visits WHERE driver_phone IS NOT NULL ORDER BY COALESCE(visit_dt, t0_dt) ASC"
    ).fetchall():
        gr_driver_phones[vr["veh_key"]] = vr["driver_phone"]

    updates: list[tuple[Any, ...]] = []
    for vm in conn.execute("SELECT veh_key, chassis_no FROM vehicles_master").fetchall():
        vk = vm["veh_key"]
        ch = vm["chassis_no"] or vk

        op = None
        psrc = None
        for src_name, raw_p in [
            ("FreeService", fs_phones.get(ch)),
            ("ItemReport", it_phones.get(ch)),
            ("Telematics", tm_phones.get(ch, (None, None))[0]),
        ]:
            p = normalize_phone(raw_p, active_bl)
            if p:
                op, psrc = p, src_name
                break

        dp = None
        for raw_d in [gr_driver_phones.get(vk), tm_phones.get(ch, (None, None))[1]]:
            p = normalize_phone(raw_d, active_bl)
            if p and p != op:
                dp = p
                break

        updates.append((op, dp, psrc, vk))

    conn.executemany(
        "UPDATE vehicles_master SET owner_phone = ?, driver_phone = ?, phone_source = ? WHERE veh_key = ?",
        updates,
    )
    if active_bl:
        placeholders = ",".join("?" for _ in active_bl)
        conn.execute(
            f"UPDATE customers_master SET primary_phone = NULL WHERE primary_phone IN ({placeholders})",
            tuple(active_bl),
        )
    return {"refreshed_vehicles": len(updates), "active_blacklist_count": len(active_bl)}


def run_full_etl(data_dir: Path | str = BASE_DIR, db_path: Path | str = DB_PATH) -> dict[str, Any]:
    """Run complete deterministic ETL across all 7 workspace files."""
    t_start = time.time()
    dpath = Path(data_dir)
    init_db(db_path)

    with db_session(db_path) as conn:
        seed_maintenance_schedules(conn)
        gr_n, gr_d = ingest_gate_register(conn, dpath / SOURCE_FILES["gate_register"])
        ag_n, ag_d = ingest_ageing_report(conn, dpath / SOURCE_FILES["ageing"])
        fs_n, fs_d = ingest_free_service_opp(conn, dpath / SOURCE_FILES["free_service"])
        tm_n, tm_d = ingest_telematics(conn, dpath / SOURCE_FILES["density"], dpath / SOURCE_FILES["visit_25km"])
        ir_n, ir_d = ingest_item_report(conn, dpath / SOURCE_FILES["item_report"])
        srm_path = dpath / SOURCE_FILES["bi_srm"]
        srm_n, srm_d = ingest_bi_srm(conn, srm_path) if srm_path.exists() else (0, 0)
        summary = rebuild_customers_and_vehicles(conn)

    return {
        "duration_sec": round(time.time() - t_start, 2),
        "ingested": {
            "visits": {"rows": gr_n, "delta": gr_d},
            "ageing_invoices": {"rows": ag_n, "delta": ag_d},
            "free_service_opp": {"rows": fs_n, "delta": fs_d},
            "telematics_unified": {"rows": tm_n, "delta": tm_d},
            "item_lines": {"rows": ir_n, "delta": ir_d},
            "bi_srm": {"rows": srm_n, "delta": srm_d},
        },
        "summary": summary,
    }


def ingest_single_source(file_type: str, file_path: Path, db_path: Path | str = DB_PATH) -> dict[str, Any]:
    """Incrementally ingest an uploaded file and refresh master scoring + conversions."""
    init_db(db_path)
    with db_session(db_path) as conn:
        if file_type == "gate_register":
            rows, delta = ingest_gate_register(conn, file_path)
        elif file_type == "ageing":
            rows, delta = ingest_ageing_report(conn, file_path)
        elif file_type == "free_service":
            rows, delta = ingest_free_service_opp(conn, file_path)
        elif file_type == "item_report":
            rows, delta = ingest_item_report(conn, file_path)
        elif file_type == "bi_srm":
            rows, delta = ingest_bi_srm(conn, file_path)
        elif file_type in ("density", "visit_25km"):
            d_path = file_path if file_type == "density" else (BASE_DIR / SOURCE_FILES["density"])
            v_path = file_path if file_type == "visit_25km" else (BASE_DIR / SOURCE_FILES["visit_25km"])
            rows, delta = ingest_telematics(conn, d_path, v_path)
        else:
            raise ValueError(f"Unsupported file_type: {file_type}")
        summary = rebuild_customers_and_vehicles(conn)
    return {"file_type": file_type, "rows_upserted": rows, "delta_rows": delta, "summary": summary}


if __name__ == "__main__":
    res = run_full_etl()
    print(json.dumps(res, indent=2))
