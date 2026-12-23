"""SQLite WAL connection manager and relational schema for Deshpriya 6080 CRM."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from backend.config import DATA_DIR, DB_PATH, SUGGESTED_STAFF_PHONES


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS visits (
    visit_key TEXT PRIMARY KEY,
    plant_code TEXT,
    plant_desc TEXT,
    veh_key TEXT NOT NULL,
    chassis_no TEXT,
    reg_no TEXT,
    customer_name TEXT,
    driver_name TEXT,
    driver_phone TEXT,
    bay TEXT,
    service_advisor TEXT,
    t0_source TEXT,
    t0_dt TEXT,
    jc_no TEXT,
    jc_type TEXT,
    mileage REAL,
    mileage_unit TEXT,
    t1_source TEXT,
    t2_source TEXT,
    t1_dt TEXT,
    t2_dt TEXT,
    expected_dt TEXT,
    t3_dt TEXT,
    t4_dt TEXT,
    t5_dt TEXT,
    t6_dt TEXT,
    visit_dt TEXT,
    t4_t1_hours REAL,
    total_frt REAL,
    status_of_veh TEXT,
    invoice_no TEXT,
    model TEXT,
    segment TEXT,
    is_unbilled_walkaway INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_visits_veh ON visits(veh_key);
CREATE INDEX IF NOT EXISTS idx_visits_chassis ON visits(chassis_no);
CREATE INDEX IF NOT EXISTS idx_visits_inv ON visits(invoice_no);
CREATE INDEX IF NOT EXISTS idx_visits_dt ON visits(visit_dt);

CREATE TABLE IF NOT EXISTS ageing_invoices (
    invoice_key TEXT PRIMARY KEY,
    customer_code TEXT,
    customer_name TEXT,
    fi_invoice_no TEXT,
    sales_invoice_no TEXT,
    invoice_date TEXT,
    profit_centre TEXT NOT NULL,
    plant TEXT,
    stream TEXT,
    is_retail INTEGER DEFAULT 1,
    grand_total REAL DEFAULT 0.0
);
CREATE INDEX IF NOT EXISTS idx_ageing_sales ON ageing_invoices(sales_invoice_no);
CREATE INDEX IF NOT EXISTS idx_ageing_cust ON ageing_invoices(customer_code);
CREATE INDEX IF NOT EXISTS idx_ageing_plant ON ageing_invoices(plant, stream, invoice_date);

CREATE TABLE IF NOT EXISTS free_service_opp (
    chassis_no TEXT PRIMARY KEY,
    last_visited_dealer TEXT,
    customer_name TEXT,
    owner_phone TEXT,
    reg_no TEXT,
    model_code TEXT,
    vehicle_invoice_date TEXT,
    fs1_date TEXT,
    fs1_odo REAL,
    fs2_date TEXT,
    fs2_odo REAL,
    fs3_date TEXT,
    fs3_odo REAL,
    visits_1y INTEGER DEFAULT 0,
    visits_6m INTEGER DEFAULT 0,
    mileage REAL
);

CREATE TABLE IF NOT EXISTS telematics_unified (
    chassis_no TEXT PRIMARY KEY,
    mpg_model TEXT,
    s_code TEXT,
    division TEXT,
    fuel_type TEXT,
    total_instances_1y INTEGER DEFAULT 0,
    total_days_25km_1y INTEGER DEFAULT 0,
    job_card_count INTEGER DEFAULT 0,
    last_visited_dealer_code TEXT,
    last_visited_dealer_name TEXT,
    last_visited_gate_dt TEXT,
    last_visited_jc_no TEXT,
    selling_dealer_code TEXT,
    selling_dealer_name TEXT,
    last_service_dealer_code TEXT,
    last_service_dealer_name TEXT,
    customer_name TEXT,
    owner_phone TEXT,
    reg_no TEXT,
    driver_name TEXT,
    driver_phone TEXT,
    latitude REAL,
    longitude REAL,
    haversine_km REAL,
    is_b2b_quarantined INTEGER DEFAULT 0,
    quarantine_reason TEXT
);

CREATE TABLE IF NOT EXISTS item_lines (
    line_key TEXT PRIMARY KEY,
    dealer_code TEXT,
    s_code TEXT,
    fert_code TEXT,
    model_desc TEXT,
    chassis_no TEXT,
    jc_no TEXT,
    order_type TEXT,
    order_type_desc TEXT,
    install_dt TEXT,
    customer_code TEXT,
    customer_name TEXT,
    jc_invoice_dt TEXT,
    odometer REAL,
    odo_unit TEXT,
    job_desc TEXT,
    material_code TEXT,
    material_desc TEXT,
    item_type TEXT,
    billing_type TEXT,
    billing_type_desc TEXT,
    failure_dt TEXT,
    job_id TEXT,
    aggregate_name TEXT,
    order_unit TEXT,
    customer_phone TEXT,
    order_qty REAL DEFAULT 0.0,
    total_tx_wo_tax REAL DEFAULT 0.0,
    free_service_flag TEXT,
    net_val_wo_tax REAL DEFAULT 0.0,
    warranty_wo_tax REAL DEFAULT 0.0,
    sa_wo_tax REAL DEFAULT 0.0,
    material_mrp REAL DEFAULT 0.0,
    total_tax REAL DEFAULT 0.0,
    is_valid_revenue INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_item_chassis ON item_lines(chassis_no);
CREATE INDEX IF NOT EXISTS idx_item_jc ON item_lines(jc_no);
CREATE INDEX IF NOT EXISTS idx_item_dt ON item_lines(jc_invoice_dt);

CREATE TABLE IF NOT EXISTS vehicle_item_intel (
    chassis_no TEXT PRIMARY KEY,
    install_dt TEXT,
    model_desc TEXT,
    customer_code TEXT,
    customer_name TEXT,
    customer_phone TEXT,
    total_item_jcs INTEGER DEFAULT 0,
    last_jc_dt TEXT,
    last_jc_odo REAL,
    last_pm_dt TEXT,
    last_pm_odo REAL,
    pm_count INTEGER DEFAULT 0,
    fs1_dt TEXT,
    fs1_odo REAL,
    fs2_dt TEXT,
    fs2_odo REAL,
    fs3_dt TEXT,
    fs3_odo REAL,
    last_tm_oil_odo REAL,
    last_diff_oil_odo REAL,
    last_hub_odo REAL,
    last_coolant_odo REAL,
    last_apda_odo REAL,
    breakdowns_90d INTEGER DEFAULT 0,
    breakdowns_all INTEGER DEFAULT 0,
    repeat_aggregate TEXT,
    item_spares_rev REAL DEFAULT 0.0,
    item_labor_rev REAL DEFAULT 0.0,
    item_warranty_rev REAL DEFAULT 0.0,
    item_total_rev REAL DEFAULT 0.0,
    avg_jc_ticket REAL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS model_bom_summary (
    platform TEXT NOT NULL,
    material_code TEXT NOT NULL,
    material_desc TEXT,
    aggregate_name TEXT,
    avg_qty REAL DEFAULT 1.0,
    median_mrp REAL DEFAULT 0.0,
    usage_count INTEGER DEFAULT 0,
    PRIMARY KEY (platform, material_code)
);

CREATE TABLE IF NOT EXISTS maintenance_schedules (
    platform TEXT PRIMARY KEY,
    label TEXT,
    obd1_pm_km INTEGER,
    obd2_pm_km INTEGER,
    obd2_first_pm_km INTEGER,
    pm_hours INTEGER,
    obd1_major_km INTEGER,
    obd2_major_km INTEGER,
    major_hours INTEGER,
    hub_km INTEGER,
    coolant_km INTEGER,
    apda_km INTEGER,
    fs_obd1_kms TEXT,
    fs_obd2_kms TEXT,
    veh_warranty_months INTEGER,
    eng_tm_warranty_months INTEGER,
    engine_oil_ltr REAL,
    tm_oil_ltr REAL,
    diff_oil_ltr REAL,
    hub_grease_gm REAL,
    coolant_ltr REAL,
    is_cng_ev_bus INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS customers_master (
    canonical_customer_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    norm_name TEXT,
    sap_codes TEXT,
    raw_names TEXT,
    vehicle_count INTEGER DEFAULT 0,
    active_6080_vehicles INTEGER DEFAULT 0,
    ltv_6080_inr REAL DEFAULT 0.0,
    otc_parts_6m_inr REAL DEFAULT 0.0,
    service_6m_inr REAL DEFAULT 0.0,
    contai_6081_inr REAL DEFAULT 0.0,
    has_6081_defection INTEGER DEFAULT 0,
    is_parts_only_leakage INTEGER DEFAULT 0,
    primary_phone TEXT,
    fleet_health_score REAL DEFAULT 100.0
);

CREATE TABLE IF NOT EXISTS vehicles_master (
    veh_key TEXT PRIMARY KEY,
    chassis_no TEXT,
    reg_no TEXT,
    model TEXT,
    segment TEXT,
    fuel_type TEXT,
    platform TEXT,
    obd_stage TEXT,
    is_cng_ev_bus INTEGER DEFAULT 0,
    is_6080_vehicle INTEGER DEFAULT 0,
    is_vecv_oem INTEGER DEFAULT 0,
    is_b2b_quarantined INTEGER DEFAULT 0,
    canonical_customer_id TEXT,
    customer_name TEXT,
    owner_phone TEXT,
    driver_phone TEXT,
    phone_source TEXT,
    install_dt TEXT,
    last_6080_visit_dt TEXT,
    last_6080_jc_type TEXT,
    visits_6080 INTEGER DEFAULT 0,
    last_pm_dt TEXT,
    last_pm_odo REAL,
    last_odo REAL,
    mileage_unit TEXT DEFAULT 'KM',
    km_per_day REAL DEFAULT 120.0,
    projected_odo REAL,
    days_since_last_visit INTEGER,
    expected_pm_days REAL,
    pm_cycle_ratio REAL,
    pm_status TEXT,
    predicted_next_pm_dt TEXT,
    major_overhaul_due INTEGER DEFAULT 0,
    major_overhaul_items TEXT,
    major_overhaul_est_inr REAL DEFAULT 0.0,
    next_fs_stage TEXT,
    next_fs_target_km REAL,
    predicted_next_fs_dt TEXT,
    fs_source TEXT,
    fs_last_dealer TEXT,
    warranty_cliff_dt TEXT,
    warranty_cliff_days INTEGER,
    warranty_type TEXT,
    ltv_6080_inr REAL DEFAULT 0.0,
    otc_parts_6m_inr REAL DEFAULT 0.0,
    is_parts_only_leakage INTEGER DEFAULT 0,
    is_6081_defector INTEGER DEFAULT 0,
    competitor_dealer TEXT,
    competitor_visit_dt TEXT,
    is_active_ghost INTEGER DEFAULT 0,
    is_unbilled_walkaway_2026 INTEGER DEFAULT 0,
    last_t0_walkaway_dt TEXT,
    last_t4_t1_hours REAL,
    breakdowns_90d INTEGER DEFAULT 0,
    is_local_medinipur INTEGER DEFAULT 0,
    days_25km_1y INTEGER DEFAULT 0,
    instances_25km_1y INTEGER DEFAULT 0,
    haversine_km REAL,
    priority_bucket TEXT,
    priority_rank_score REAL DEFAULT 0.0,
    revenue_at_risk_score REAL DEFAULT 0.0,
    est_ticket_inr REAL DEFAULT 0.0,
    recommended_template TEXT DEFAULT 'T1',
    action_reason TEXT,
    last_call_date TEXT,
    last_disposition TEXT,
    last_callback_date TEXT,
    srm_lead_status TEXT,
    srm_last_call_status TEXT,
    srm_process_type TEXT,
    srm_service_due_dt TEXT,
    srm_booking_id TEXT,
    srm_booking_taken INTEGER DEFAULT 0,
    srm_converted INTEGER DEFAULT 0,
    srm_lost_customer INTEGER DEFAULT 0,
    srm_telematics_enabled TEXT,
    srm_last_service_dt TEXT,
    srm_last_service_km REAL
);
CREATE INDEX IF NOT EXISTS idx_vm_bucket ON vehicles_master(priority_bucket, priority_rank_score DESC);
CREATE INDEX IF NOT EXISTS idx_vm_chassis ON vehicles_master(chassis_no);
CREATE INDEX IF NOT EXISTS idx_vm_cust ON vehicles_master(canonical_customer_id);
CREATE INDEX IF NOT EXISTS idx_vm_fs ON vehicles_master(next_fs_stage, predicted_next_fs_dt);
CREATE INDEX IF NOT EXISTS idx_vm_pm ON vehicles_master(pm_status, predicted_next_pm_dt);
CREATE INDEX IF NOT EXISTS idx_vm_owner_ph ON vehicles_master(owner_phone);
CREATE INDEX IF NOT EXISTS idx_vm_driver_ph ON vehicles_master(driver_phone);

CREATE TABLE IF NOT EXISTS srm_leads (
    srm_key TEXT PRIMARY KEY,
    chassis_no TEXT NOT NULL,
    reg_no TEXT,
    engine_no TEXT,
    model TEXT,
    state_name TEXT,
    cal_day TEXT,
    cal_month TEXT,
    lead_gen_dt TEXT,
    process_type TEXT,
    sub_process TEXT,
    service_type TEXT,
    prediction_logic TEXT,
    sale_dt TEXT,
    service_due_dt TEXT,
    last_service_dt TEXT,
    last_service_km REAL,
    last_service_type TEXT,
    last_service_dealer TEXT,
    srm_customer_type TEXT,
    telematics_enabled TEXT,
    rr_status TEXT,
    flagged_status TEXT,
    lead_status TEXT,
    last_call_status TEXT,
    attempts INTEGER DEFAULT 0,
    first_attempted_dt TEXT,
    last_attempted_dt TEXT,
    first_contacted_dt TEXT,
    last_contacted_dt TEXT,
    booking_taken INTEGER DEFAULT 0,
    booking_id TEXT,
    booking_slot TEXT,
    bay_no TEXT,
    booking_duration TEXT,
    first_booking_dt TEXT,
    last_booking_dt TEXT,
    converted INTEGER DEFAULT 0,
    conversion_type TEXT,
    actual_service_type TEXT,
    jc_ro_no TEXT,
    jc_ro_open_dt TEXT,
    jc_ro_bill_dt TEXT,
    jc_ro_workshop TEXT,
    lost_customer INTEGER DEFAULT 0,
    visit_soon_case TEXT,
    campaign_id_srm TEXT,
    campaign_desc_srm TEXT,
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_srm_chassis ON srm_leads(chassis_no);
CREATE INDEX IF NOT EXISTS idx_srm_month ON srm_leads(cal_month);
CREATE INDEX IF NOT EXISTS idx_srm_due ON srm_leads(service_due_dt);

CREATE TABLE IF NOT EXISTS cre_outreach_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    veh_key TEXT NOT NULL,
    chassis_no TEXT,
    campaign_id INTEGER,
    contact_phone TEXT,
    call_date TEXT NOT NULL,
    cre_name TEXT NOT NULL,
    bucket TEXT,
    outcome TEXT NOT NULL,
    competitor_name TEXT,
    actual_odometer_reported REAL,
    callback_date TEXT,
    notes TEXT,
    verified_conversion_jc_no TEXT,
    verified_conversion_dt TEXT,
    recovered_revenue_inr REAL DEFAULT 0.0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_outreach_veh ON cre_outreach_log(veh_key, call_date DESC);

CREATE TABLE IF NOT EXISTS campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    daily_cap INTEGER NOT NULL DEFAULT 20,
    focus TEXT NOT NULL DEFAULT 'balanced',
    status TEXT NOT NULL DEFAULT 'active', -- 'active' | 'completed' | 'archived'
    offer_note TEXT,
    created_by TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS phone_blacklist (
    phone_e164 TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'active', -- 'active' | 'suggested' | 'dismissed'
    reason TEXT,
    added_by TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entity_merge_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cust_id_a TEXT NOT NULL,
    name_a TEXT NOT NULL,
    cust_id_b TEXT NOT NULL,
    name_b TEXT NOT NULL,
    similarity REAL NOT NULL,
    shared_signal TEXT,
    status TEXT NOT NULL DEFAULT 'pending', -- 'pending' | 'approved' | 'rejected'
    resolved_at TEXT,
    UNIQUE(cust_id_a, cust_id_b)
);

CREATE TABLE IF NOT EXISTS ingest_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at TEXT NOT NULL,
    source_name TEXT NOT NULL,
    rows_read INTEGER DEFAULT 0,
    rows_upserted INTEGER DEFAULT 0,
    delta_rows INTEGER DEFAULT 0,
    duration_sec REAL DEFAULT 0.0,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'cre', -- 'admin' | 'cre'
    password_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def get_connection(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    """Open a SQLite connection configured with WAL mode and Row factory."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    return conn


@contextmanager
def db_session(db_path: Path | str = DB_PATH) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a committed/rolled-back SQLite connection."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | str = DB_PATH) -> None:
    """Initialize all tables, run safe additive migrations, and seed defaults."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        # Safe additive migration for pre-existing cre_outreach_log tables
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(cre_outreach_log)").fetchall()}
        if "campaign_id" not in cols:
            conn.execute("ALTER TABLE cre_outreach_log ADD COLUMN campaign_id INTEGER")
        if "contact_phone" not in cols:
            conn.execute("ALTER TABLE cre_outreach_log ADD COLUMN contact_phone TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_outreach_camp_phone ON cre_outreach_log(campaign_id, contact_phone)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_outreach_camp_veh ON cre_outreach_log(campaign_id, veh_key)")

        # Safe additive migration for VECV SRM columns on vehicles_master
        vm_cols = {r["name"] for r in conn.execute("PRAGMA table_info(vehicles_master)").fetchall()}
        srm_vm_cols = [
            ("srm_lead_status", "TEXT"),
            ("srm_last_call_status", "TEXT"),
            ("srm_process_type", "TEXT"),
            ("srm_service_due_dt", "TEXT"),
            ("srm_booking_id", "TEXT"),
            ("srm_booking_taken", "INTEGER DEFAULT 0"),
            ("srm_converted", "INTEGER DEFAULT 0"),
            ("srm_lost_customer", "INTEGER DEFAULT 0"),
            ("srm_telematics_enabled", "TEXT"),
            ("srm_last_service_dt", "TEXT"),
            ("srm_last_service_km", "REAL"),
        ]
        for col_name, col_type in srm_vm_cols:
            if col_name not in vm_cols:
                conn.execute(f"ALTER TABLE vehicles_master ADD COLUMN {col_name} {col_type}")

        # Seed default active campaign if none exist
        camp_cnt = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        if camp_cnt == 0:
            from datetime import datetime, timedelta
            from backend.whatsapp import get_ist_today
            today_ist = get_ist_today()
            end_ist = (datetime.strptime(today_ist, "%Y-%m-%d") + timedelta(days=14)).strftime("%Y-%m-%d")
            conn.execute(
                """
                INSERT INTO campaigns(name, start_date, end_date, daily_cap, focus, status, offer_note, created_by, created_at)
                VALUES (
                    'Dec 2026 Year-End Service Camp',
                    ?,
                    ?,
                    20,
                    'balanced',
                    'active',
                    'Free Checkup + 5% off Parts & 10% off Labor on servicing',
                    'system',
                    datetime('now')
                )
                """,
                (today_ist, end_ist),
            )

        for phone, reason in SUGGESTED_STAFF_PHONES:
            conn.execute(
                """
                INSERT OR IGNORE INTO phone_blacklist(phone_e164, status, reason, added_by, created_at)
                VALUES (?, 'suggested', ?, 'system_audit', datetime('now'))
                """,
                (phone, reason),
            )
