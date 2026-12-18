"""Official VECV Eicher BSVI OBDI & OBDII maintenance, coupon, warranty, and lubricant specs."""
import json
import re
import sqlite3
from typing import Any


PLATFORM_SPECS: dict[str, dict[str, Any]] = {
    "LD_DIESEL": {
        "label": "LD Diesel (E366/E474: Pro 2049-2110E, Starline)",
        "obd1_pm_km": 50000,
        "obd2_pm_km": 60000,
        "obd2_first_pm_km": 60000,
        "pm_hours": None,
        "obd1_major_km": 100000,
        "obd2_major_km": 120000,
        "major_hours": None,
        "hub_km": 120000,
        "coolant_km": 300000,
        "apda_km": 200000,
        "fs_obd1_kms": [50000, 100000, 150000],
        "fs_obd2_kms": [60000, 120000, 180000],
        "veh_warranty_months": 24,
        "eng_tm_warranty_months": 36,
        "engine_oil_ltr": 10.0,
        "tm_oil_ltr": 3.5,
        "diff_oil_ltr": 4.5,
        "hub_grease_gm": 1400.0,
        "coolant_ltr": 10.0,
        "is_cng_ev_bus": 0,
        "default_major_est_inr": 26500.0,
        "default_pm_est_inr": 11500.0,
    },
    "MD_DIESEL": {
        "label": "MD Diesel (E494: Pro 2110XP-3019, Skyline Pro)",
        "obd1_pm_km": 60000,
        "obd2_pm_km": 80000,
        "obd2_first_pm_km": 40000,
        "pm_hours": None,
        "obd1_major_km": 120000,
        "obd2_major_km": 120000,
        "major_hours": None,
        "hub_km": 160000,
        "coolant_km": 300000,
        "apda_km": 280000,
        "fs_obd1_kms": [60000, 120000, 180000],
        "fs_obd2_kms": [40000, 120000, 200000],
        "veh_warranty_months": 24,
        "eng_tm_warranty_months": 48,
        "engine_oil_ltr": 14.0,
        "tm_oil_ltr": 6.5,
        "diff_oil_ltr": 8.5,
        "hub_grease_gm": 1800.0,
        "coolant_ltr": 14.0,
        "is_cng_ev_bus": 0,
        "default_major_est_inr": 34500.0,
        "default_pm_est_inr": 15500.0,
    },
    "HD_DIESEL": {
        "label": "HD Diesel (VEDX5/8: Pro 6016-6055TT, 8055TT)",
        "obd1_pm_km": 80000,
        "obd2_pm_km": 100000,
        "obd2_first_pm_km": 50000,
        "pm_hours": None,
        "obd1_major_km": 120000,
        "obd2_major_km": 150000,
        "major_hours": None,
        "hub_km": 200000,
        "coolant_km": 600000,
        "apda_km": 200000,
        "fs_obd1_kms": [40000, 120000],
        "fs_obd2_kms": [50000, 150000],
        "veh_warranty_months": 24,
        "eng_tm_warranty_months": 48,
        "engine_oil_ltr": 23.5,
        "tm_oil_ltr": 13.0,
        "diff_oil_ltr": 16.0,
        "hub_grease_gm": 3200.0,
        "coolant_ltr": 26.0,
        "is_cng_ev_bus": 0,
        "default_major_est_inr": 48500.0,
        "default_pm_est_inr": 21500.0,
    },
    "LMD_TIPPER": {
        "label": "LMD Tippers (E474/E494: Pro 2055T-2110XPT)",
        "obd1_pm_km": 40000,
        "obd2_pm_km": 40000,
        "obd2_first_pm_km": 40000,
        "pm_hours": 1000,
        "obd1_major_km": 80000,
        "obd2_major_km": 80000,
        "major_hours": 2500,
        "hub_km": 80000,
        "coolant_km": 240000,
        "apda_km": 160000,
        "fs_obd1_kms": [40000, 80000, 120000],
        "fs_obd2_kms": [40000, 80000, 120000],
        "veh_warranty_months": 24,
        "eng_tm_warranty_months": 36,
        "engine_oil_ltr": 10.0,
        "tm_oil_ltr": 5.5,
        "diff_oil_ltr": 7.0,
        "hub_grease_gm": 1600.0,
        "coolant_ltr": 10.0,
        "is_cng_ev_bus": 0,
        "default_major_est_inr": 32000.0,
        "default_pm_est_inr": 14500.0,
    },
    "HD_TIPPER": {
        "label": "HD Tippers & TMs (VEDX5/8: 6019T-6035TM, 8028/8035)",
        "obd1_pm_km": 45000,
        "obd2_pm_km": 45000,
        "obd2_first_pm_km": 45000,
        "pm_hours": 1500,
        "obd1_major_km": 90000,
        "obd2_major_km": 90000,
        "major_hours": 3000,
        "hub_km": 90000,
        "coolant_km": 300000,
        "apda_km": 150000,
        "fs_obd1_kms": [],
        "fs_obd2_kms": [],
        "veh_warranty_months": 24,
        "eng_tm_warranty_months": 36,
        "engine_oil_ltr": 23.5,
        "tm_oil_ltr": 13.0,
        "diff_oil_ltr": 22.0,
        "hub_grease_gm": 3600.0,
        "coolant_ltr": 28.0,
        "is_cng_ev_bus": 0,
        "default_major_est_inr": 54000.0,
        "default_pm_est_inr": 23500.0,
    },
    "CNG_LD": {
        "label": "CNG LD (E483: Pro 2049-2110, Skyline 2070E-2090L)",
        "obd1_pm_km": 20000,
        "obd2_pm_km": 20000,
        "obd2_first_pm_km": 20000,
        "pm_hours": None,
        "obd1_major_km": 160000,
        "obd2_major_km": 160000,
        "major_hours": None,
        "hub_km": 120000,
        "coolant_km": 300000,
        "apda_km": 200000,
        "fs_obd1_kms": [20000, 40000, 60000],
        "fs_obd2_kms": [20000, 40000, 60000],
        "veh_warranty_months": 24,
        "eng_tm_warranty_months": 36,
        "engine_oil_ltr": 9.0,
        "tm_oil_ltr": 3.5,
        "diff_oil_ltr": 4.5,
        "hub_grease_gm": 1400.0,
        "coolant_ltr": 10.0,
        "is_cng_ev_bus": 1,
        "default_major_est_inr": 22000.0,
        "default_pm_est_inr": 9500.0,
    },
    "CNG_MDHD": {
        "label": "CNG MD/HD (E494/E694: Pro 2110XP+-6028 CNG)",
        "obd1_pm_km": 20000,
        "obd2_pm_km": 30000,
        "obd2_first_pm_km": 30000,
        "pm_hours": None,
        "obd1_major_km": 150000,
        "obd2_major_km": 160000,
        "major_hours": None,
        "hub_km": 120000,
        "coolant_km": 300000,
        "apda_km": 210000,
        "fs_obd1_kms": [20000, 50000, 80000],
        "fs_obd2_kms": [30000, 60000, 90000],
        "veh_warranty_months": 24,
        "eng_tm_warranty_months": 48,
        "engine_oil_ltr": 14.0,
        "tm_oil_ltr": 6.5,
        "diff_oil_ltr": 9.0,
        "hub_grease_gm": 1800.0,
        "coolant_ltr": 14.0,
        "is_cng_ev_bus": 1,
        "default_major_est_inr": 29000.0,
        "default_pm_est_inr": 12500.0,
    },
    "EV": {
        "label": "EV (Pro 2049/2055 EV, Skyline Pro E 3012)",
        "obd1_pm_km": 40000,
        "obd2_pm_km": 40000,
        "obd2_first_pm_km": 40000,
        "pm_hours": None,
        "obd1_major_km": 120000,
        "obd2_major_km": 120000,
        "major_hours": None,
        "hub_km": 120000,
        "coolant_km": 160000,
        "apda_km": None,
        "fs_obd1_kms": [40000, 80000, 120000],
        "fs_obd2_kms": [40000, 80000, 120000],
        "veh_warranty_months": 24,
        "eng_tm_warranty_months": 36,
        "engine_oil_ltr": 0.0,
        "tm_oil_ltr": 2.5,
        "diff_oil_ltr": 4.0,
        "hub_grease_gm": 1400.0,
        "coolant_ltr": 12.0,
        "is_cng_ev_bus": 1,
        "default_major_est_inr": 14000.0,
        "default_pm_est_inr": 6500.0,
    },
}


def classify_platform(model: str | None, segment: str | None, fuel: str | None, mileage_unit: str | None = "KM") -> str:
    """Map raw Eicher model/segment/fuel/mileage-unit to one of 8 VECV schedule platforms."""
    m = (model or "").upper().strip()
    seg = (segment or "").upper().strip()
    fl = (fuel or "").upper().strip()
    unit = (mileage_unit or "KM").upper().strip()

    if "EV" in fl or "ELEC" in fl or re.search(r"\bEV\b|PRO\s*E\b|3012\s*E\b", m):
        return "EV"

    is_cng = "CNG" in fl or "CNG" in m
    if is_cng:
        if any(tok in m for tok in ("2110XP", "2114", "2118", "3010", "3012", "3015", "3018", "3019", "6028", "6019")):
            return "CNG_MDHD"
        return "CNG_LD"

    is_tipper_tm = bool(
        unit == "H"
        or re.search(r"(2055T|2080XPT|2095T|2110XPT|6019T|6028T|6028TM|6035T|6035TM|8028|8035|TIPPER|RMC|\bTM\b)", m)
    )
    if is_tipper_tm:
        if seg == "HD" or any(tok in m for tok in ("6019", "6028", "6035", "8028", "8035", "5532", "5540")):
            return "HD_TIPPER"
        return "LMD_TIPPER"

    if seg == "HD" or any(tok in m for tok in ("6016", "6019", "6026", "6028", "6035", "6040", "6041", "6042", "6046", "6048", "6055", "8049", "8055")):
        return "HD_DIESEL"

    if any(tok in m for tok in ("2110XP", "2114", "2118", "3010", "3012", "3014", "3015", "3016", "3018", "3019", "SKYLINE PRO")):
        return "MD_DIESEL"

    return "LD_DIESEL"


def get_pm_interval_km(platform: str, obd_stage: str, pm_count: int = 0) -> int:
    """Return PM interval in km considering OBDI vs OBDII and 1st-PM exceptions."""
    spec = PLATFORM_SPECS.get(platform, PLATFORM_SPECS["LD_DIESEL"])
    if obd_stage == "OBDII":
        if pm_count == 0 and spec.get("obd2_first_pm_km"):
            return int(spec["obd2_first_pm_km"])
        return int(spec["obd2_pm_km"])
    return int(spec["obd1_pm_km"])


def get_fs_targets(platform: str, obd_stage: str, model: str | None = None) -> list[int]:
    """Return list of FS coupon target odometers in km."""
    spec = PLATFORM_SPECS.get(platform, PLATFORM_SPECS["LD_DIESEL"])
    m = (model or "").upper()
    if "3019" in m:
        return [40000, 120000] if obd_stage == "OBDII" else [60000, 120000]
    return list(spec["fs_obd2_kms"] if obd_stage == "OBDII" else spec["fs_obd1_kms"])


def get_major_interval_km(platform: str, obd_stage: str) -> int:
    """Return Major Aggregate Overhaul milestone interval in km."""
    spec = PLATFORM_SPECS.get(platform, PLATFORM_SPECS["LD_DIESEL"])
    return int(spec["obd2_major_km"] if obd_stage == "OBDII" else spec["obd1_major_km"])


def get_oem_lubricant_quote(platform: str, is_cng_ev_bus: bool) -> list[dict[str, Any]]:
    """Return structured OEM lubricant/consumable specs for pre-quoting."""
    spec = PLATFORM_SPECS.get(platform, PLATFORM_SPECS["LD_DIESEL"])
    items: list[dict[str, Any]] = []
    if spec["engine_oil_ltr"] > 0:
        items.append({
            "item": "EICHER Life Max Green / Engine Oil",
            "qty": f"{spec['engine_oil_ltr']} L",
            "est_inr": round(spec["engine_oil_ltr"] * 440),
        })
    if spec["tm_oil_ltr"] > 0:
        items.append({
            "item": "Transmission (T/M) Gear Oil",
            "qty": f"{spec['tm_oil_ltr']} L",
            "est_inr": round(spec["tm_oil_ltr"] * 420),
        })
    if spec["diff_oil_ltr"] > 0:
        items.append({
            "item": "Differential / Rear Axle Oil",
            "qty": f"{spec['diff_oil_ltr']} L",
            "est_inr": round(spec["diff_oil_ltr"] * 430),
        })
    if spec["hub_grease_gm"] > 0:
        items.append({
            "item": "Front & Rear Hub Grease + Oil Seals",
            "qty": f"{int(spec['hub_grease_gm'])} g",
            "est_inr": round((spec["hub_grease_gm"] / 1000.0) * 650 + 2400),
        })
    if not is_cng_ev_bus:
        items.append({
            "item": "Fuel Filters + AdBlue Dosing Filter",
            "qty": "1 Set",
            "est_inr": 3800,
        })
    else:
        items.append({
            "item": "Filters / Spark Plug / HV Inspection Kit",
            "qty": "1 Set",
            "est_inr": 2800,
        })
    return items


def seed_maintenance_schedules(conn: sqlite3.Connection) -> None:
    """Persist official maintenance schedule specs into SQLite."""
    rows = []
    for platform, s in PLATFORM_SPECS.items():
        rows.append((
            platform,
            s["label"],
            s["obd1_pm_km"],
            s["obd2_pm_km"],
            s["obd2_first_pm_km"],
            s["pm_hours"],
            s["obd1_major_km"],
            s["obd2_major_km"],
            s["major_hours"],
            s["hub_km"],
            s["coolant_km"],
            s["apda_km"],
            json.dumps(s["fs_obd1_kms"]),
            json.dumps(s["fs_obd2_kms"]),
            s["veh_warranty_months"],
            s["eng_tm_warranty_months"],
            s["engine_oil_ltr"],
            s["tm_oil_ltr"],
            s["diff_oil_ltr"],
            s["hub_grease_gm"],
            s["coolant_ltr"],
            s["is_cng_ev_bus"],
        ))
    conn.executemany(
        """
        INSERT OR REPLACE INTO maintenance_schedules (
            platform, label, obd1_pm_km, obd2_pm_km, obd2_first_pm_km, pm_hours,
            obd1_major_km, obd2_major_km, major_hours, hub_km, coolant_km, apda_km,
            fs_obd1_kms, fs_obd2_kms, veh_warranty_months, eng_tm_warranty_months,
            engine_oil_ltr, tm_oil_ltr, diff_oil_ltr, hub_grease_gm, coolant_ltr, is_cng_ev_bus
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
