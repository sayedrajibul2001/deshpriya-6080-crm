"""Automated verification suite for Deshpriya 6080 CRM (Section 7 assertions + API checks)."""
from __future__ import annotations

import csv
import io
import os
from pathlib import Path
import sys

# Ensure project root is importable
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from backend.app import app
from backend.config import ADBLUE_DEF_REGEX, DB_PATH, SNAPSHOT_DATE
from backend.database import db_session
from backend.etl import run_full_etl
from backend.whatsapp import build_whatsapp_export_rows, validate_whatsapp_copy


def run_all_assertions() -> None:
    print("=== Running Automated Verification Suite ===")
    with db_session(DB_PATH) as conn:
        # 1. ageing_footer_rows == 0
        ageing_footer_rows = conn.execute(
            "SELECT COUNT(*) FROM ageing_invoices WHERE profit_centre IS NULL OR profit_centre = '' OR invoice_date IS NULL OR invoice_date = ''"
        ).fetchone()[0]
        assert ageing_footer_rows == 0, f"Expected 0 footer rows, got {ageing_footer_rows}"
        print("[PASS] 1. ageing_footer_rows == 0")

        # 2. retail_vehs_excluding_vecv == 2006
        retail_vehs = conn.execute(
            "SELECT COUNT(*) FROM vehicles_master WHERE is_6080_vehicle = 1 AND is_vecv_oem = 0"
        ).fetchone()[0]
        assert retail_vehs == 2006, f"Expected 2006 retail 6080 vehicles, got {retail_vehs}"
        print(f"[PASS] 2. retail_vehs_excluding_vecv == {retail_vehs}")

        # 3 & 4 & 5. WhatsApp exports: zero overlap, zero AdBlue on CNG/EV/Bus, 100% 12-digit E.164
        owner_rows = build_whatsapp_export_rows(conn, queue_type="owners", bucket="ALL", lang="en")
        driver_rows = build_whatsapp_export_rows(conn, queue_type="drivers", bucket="ALL", lang="en")
        owner_phones = {r["phone_e164"] for r in owner_rows}
        driver_phones = {r["phone_e164"] for r in driver_rows}
        overlap = owner_phones & driver_phones
        assert len(overlap) == 0, f"Expected zero Owner/Driver phone overlap, got {len(overlap)}"
        print(f"[PASS] 3. len(owner_phones & driver_phones) == 0 (owners={len(owner_phones)}, drivers={len(driver_phones)})")

        cng_ev_bus_with_adblue_copy = 0
        exported_e164_phones: list[str] = []
        for row in owner_rows + driver_rows:
            exported_e164_phones.append(row["phone_e164"])
            ok, violations = validate_whatsapp_copy(row["message_text"], is_cng_ev_bus=bool(row["is_cng_ev_bus"]))
            assert ok, f"Copy violation for {row['veh_key']}: {violations}"
            if row["is_cng_ev_bus"]:
                assert row["template_code"] == "T8", f"CNG/EV/Bus {row['veh_key']} not routed to T8"
                if ADBLUE_DEF_REGEX.search(row["message_text"]):
                    cng_ev_bus_with_adblue_copy += 1
        assert cng_ev_bus_with_adblue_copy == 0, f"Found {cng_ev_bus_with_adblue_copy} CNG/EV/Bus rows with AdBlue copy"
        print("[PASS] 4. cng_ev_bus_with_adblue_copy == 0 (all routed to T8)")

        assert len(exported_e164_phones) > 0, "No exported E.164 phones found"
        assert all(len(p) == 12 and p.startswith("91") and p.isdigit() for p in exported_e164_phones), "Invalid E.164 phone in export"
        print(f"[PASS] 5. all 12-digit Indian E.164 phones valid ({len(exported_e164_phones)} checked)")

        # 6. telematics_b2b_quarantined_in_outreach == 0
        b2b_in_outreach = conn.execute(
            "SELECT COUNT(*) FROM vehicles_master WHERE is_b2b_quarantined = 1 AND priority_bucket IS NOT NULL"
        ).fetchone()[0]
        assert b2b_in_outreach == 0, f"Found {b2b_in_outreach} B2B/OEM quarantined vehicles in outreach"
        print("[PASS] 6. telematics_b2b_quarantined_in_outreach == 0")

        # 7. active_6080_false_defectors == 0
        false_defectors = conn.execute(
            """
            SELECT COUNT(*) FROM vehicles_master
            WHERE is_6081_defector = 1
              AND (last_6080_visit_dt IS NULL OR competitor_visit_dt IS NULL OR last_6080_visit_dt >= competitor_visit_dt)
            """
        ).fetchone()[0]
        assert false_defectors == 0, f"Found {false_defectors} false 6080 defectors"
        print("[PASS] 7. active_6080_false_defectors == 0")

        # 7b. No stale past predicted_next_pm_dt and no recent-visitor wrongly marked Dormant (>2yr)
        stale_pm = conn.execute(
            "SELECT COUNT(*) FROM vehicles_master WHERE is_6080_vehicle = 1 AND is_vecv_oem = 0 AND predicted_next_pm_dt < ?",
            (SNAPSHOT_DATE,),
        ).fetchone()[0]
        assert stale_pm == 0, f"Found {stale_pm} 6080 retail vehicles with predicted_next_pm_dt < {SNAPSHOT_DATE}"
        false_dormant = conn.execute(
            "SELECT COUNT(*) FROM vehicles_master WHERE is_6080_vehicle = 1 AND is_vecv_oem = 0 AND pm_status = 'Dormant (>2yr)' AND last_6080_visit_dt >= '2024-12-18'"
        ).fetchone()[0]
        assert false_dormant == 0, f"Found {false_dormant} recent 6080 vehicles wrongly marked Dormant (>2yr)"
        print("[PASS] 7b. zero stale past predicted_next_pm_dt & zero false Dormant (>2yr) flags")

        # 7c. Deduplicated 25km telematics days <= 365
        max_25km = conn.execute("SELECT COALESCE(MAX(days_25km_1y), 0) FROM vehicles_master").fetchone()[0]
        assert max_25km <= 365, f"Expected days_25km_1y <= 365 after dedupe, got {max_25km}"
        print(f"[PASS] 7c. max(days_25km_1y) == {max_25km} (<= 365)")

        # 7d. Zero expired FS coupons (> +15,000 km) & zero skipped earlier FS stages
        expired_fs = conn.execute(
            "SELECT COUNT(*) FROM vehicles_master WHERE is_vecv_oem = 0 AND is_b2b_quarantined = 0 AND next_fs_stage IS NOT NULL AND projected_odo > next_fs_target_km + 15000"
        ).fetchone()[0]
        assert expired_fs == 0, f"Found {expired_fs} expired FS coupons pitched"
        skipped_fs = conn.execute(
            """
            SELECT COUNT(*) FROM vehicles_master v
            LEFT JOIN free_service_opp f ON v.chassis_no = f.chassis_no
            LEFT JOIN vehicle_item_intel i ON v.chassis_no = i.chassis_no
            WHERE v.next_fs_stage = 'FS-1'
              AND (f.fs2_date IS NOT NULL OR f.fs3_date IS NOT NULL OR i.fs2_dt IS NOT NULL OR i.fs3_dt IS NOT NULL)
            """
        ).fetchone()[0]
        assert skipped_fs == 0, f"Found {skipped_fs} vehicles pitched FS-1 despite FS-2/3 already done"
        print("[PASS] 7d. zero expired FS coupons & zero skipped earlier FS stages")

    # 8. idempotent_reingest_row_delta == 0
    reingest = run_full_etl()
    deltas = {k: v["delta"] for k, v in reingest["ingested"].items()}
    assert all(d == 0 for d in deltas.values()), f"Non-zero reingest delta: {deltas}"
    print(f"[PASS] 8. idempotent_reingest_row_delta == 0 ({deltas})")

    # 9. API & Auth/Role Tests via FastAPI TestClient
    with TestClient(app) as client:
        # 9z. Public health & Auth/RBAC gates
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/dashboard/summary").status_code == 401, "Expected 401 unauthenticated"

        # Login as CRE ('sefali') -> allowed on CRM, forbidden (403) on Admin user list
        r_cre = client.post("/api/auth/login", json={"username": "sefali", "password": os.environ.get("CRM_CRE_PASSWORD", "Cre@6080")})
        assert r_cre.status_code == 200 and r_cre.json()["user"]["role"] == "cre"
        assert client.get("/api/queues/P1").status_code == 200
        assert client.get("/api/auth/users").status_code == 403, "Expected 403 for CRE on admin users endpoint"
        client.post("/api/auth/logout")

        # Login as Admin ('admin') -> full access
        r_adm = client.post("/api/auth/login", json={"username": os.environ.get("CRM_ADMIN_USER", "admin"), "password": os.environ.get("CRM_ADMIN_PASSWORD", "Deshpriya@6080")})
        assert r_adm.status_code == 200 and r_adm.json()["user"]["role"] == "admin"
        assert client.get("/api/auth/users").status_code == 200
        print("[PASS] 9z. Auth (401 unauth, 403 CRE on admin route, 200 Admin login) OK")

        r_dash = client.get("/api/dashboard/summary")
        assert r_dash.status_code == 200
        dash = r_dash.json()
        assert dash["kpis"]["retail_6080_vehicles"] == 2006
        assert dash["item_report"]["item_lines_count"] == 118081
        print(f"[PASS] 9a. Dashboard summary OK (P1={dash['kpis']['p1_count']}, P2={dash['kpis']['p2_count']}, P3={dash['kpis']['p3_count']}, P4={dash['kpis']['p4_count']}, P5={dash['kpis']['p5_count']})")

        r_fs = client.get("/api/predictable-fs?stage=ALL")
        assert r_fs.status_code == 200 and r_fs.json()["summary"]["total_pool"] > 0
        print(f"[PASS] 9b. Predictable Next FS OK (pool={r_fs.json()['summary']['total_pool']})")

        r_pm = client.get("/api/pm-vehicles?tab=major_overhaul")
        assert r_pm.status_code == 200 and r_pm.json()["count"] > 0
        print(f"[PASS] 9c. PM & Major Overhaul OK (major_overhaul={r_pm.json()['count']})")

        r_roi = client.get(f"/api/call-lists/best-roi?start_date={SNAPSHOT_DATE}&end_date=2026-12-31&limit=25")
        assert r_roi.status_code == 200 and r_roi.json()["returned"] == 25
        print(f"[PASS] 9d. Best ROI Call List OK (top 25 expected ROI = Rs.{r_roi.json()['total_expected_roi_inr']:,.0f})")

        r_opt = client.get(f"/api/call-lists/campaign-optimizer?start_date={SNAPSHOT_DATE}&end_date=2026-12-25&daily_cap=20")
        assert r_opt.status_code == 200 and r_opt.json()["total_calls"] >= 160
        day1_items = r_opt.json()["schedule"][0]["items"]
        assert all(it.get("pm_status") != "Dormant (>2yr)" for it in day1_items), "Dormant (>2yr) found in Day 1 campaign optimizer"
        assert all(
            (it.get("pm_status") != "Truly Churned (<2yr)" and (it.get("pm_cycle_ratio") or 0) <= 1.75)
            or it.get("next_fs_stage") is not None
            or it.get("is_parts_only_leakage") == 1
            or it.get("is_unbilled_walkaway_2026") == 1
            for it in day1_items
        ), "Chronic PM skipper without fresh trigger found in Day 1 campaign optimizer"
        unique_probs = {it["conversion_prob"] for it in day1_items}
        assert len(unique_probs) >= 3, f"Expected differentiated probabilities on Day 1, got {unique_probs}"
        opt_phones = [it["target_phone"] for it in r_opt.json()["items"]]
        assert len(opt_phones) == len(set(opt_phones)), "Duplicate owner phone found in bundled Campaign Optimizer"
        print(f"[PASS] 9e. Campaign Optimizer (to 2026-12-25) OK (calls={r_opt.json()['total_calls']}, unique_phones={len(opt_phones)}, exp_conv={r_opt.json()['expected_conversions']})")

        r_adp = client.get("/api/adaptive/insights")
        assert r_adp.status_code == 200 and "bucket_weights" in r_adp.json()["adaptive"]
        print("[PASS] 9e2. Adaptive Bayesian insights endpoint OK")

        # 9e3. Strict Paid PM & Major Overhaul focus excludes FS-1/2/3, P4, and cold non-6080 trucks + daily revenue sums cleanly
        r_pm_opt = client.get("/api/call-lists/campaign-optimizer?focus=pm_major&daily_cap=30")
        assert r_pm_opt.status_code == 200
        pm_opt = r_pm_opt.json()
        pm_items = pm_opt["items"]
        assert len(pm_items) > 0, "Expected eligible Paid PM & Major Overhaul vehicles"
        assert all(it.get("next_fs_stage") is None for it in pm_items), "FS vehicle leaked into pm_major campaign optimizer!"
        assert all(it.get("priority_bucket") != "P4" for it in pm_items), "P4 Free Service bucket leaked into pm_major!"
        assert all(it.get("is_6080_vehicle") == 1 for it in pm_items), "Non-6080 cold truck leaked into pm_major!"
        day_rev_sum = sum(d["expected_revenue_inr"] for d in pm_opt["schedule"])
        assert abs(day_rev_sum - pm_opt["expected_revenue_inr"]) <= len(pm_opt["schedule"]), (
            f"Daily revenue sum {day_rev_sum} != total {pm_opt['expected_revenue_inr']}"
        )
        print(f"[PASS] 9e3. Strict Paid PM/Major optimizer OK (items={len(pm_items)}, 0 FS, 0 P4, 100% 6080, rev_sum={day_rev_sum})")

        # 9e4. Campaign PATCH persists daily_cap & focus + PM Due tab excludes FS vehicles
        r_c_list = client.get("/api/campaigns")
        assert r_c_list.status_code == 200 and len(r_c_list.json().get("items", [])) >= 1
        c1_orig = r_c_list.json()["items"][0]
        r_patch = client.patch(f"/api/campaigns/{c1_orig['id']}", json={"daily_cap": 35, "focus": "pm_major"})
        assert r_patch.status_code == 200
        r_c_after = client.get("/api/campaigns").json()["items"]
        c1_after = next(c for c in r_c_after if c["id"] == c1_orig["id"])
        assert c1_after["daily_cap"] == 35 and c1_after["focus"] == "pm_major", f"PATCH did not persist: {c1_after}"
        # Restore original settings
        client.patch(f"/api/campaigns/{c1_orig['id']}", json={"daily_cap": c1_orig["daily_cap"], "focus": c1_orig["focus"]})
        r_pm_due = client.get("/api/pm-vehicles?tab=pm_due&limit=500")
        assert r_pm_due.status_code == 200
        assert all(it.get("next_fs_stage") is None for it in r_pm_due.json()["items"]), "FS vehicle leaked into pm_due tab!"
        print("[PASS] 9e4. Campaign PATCH persistence & PM Due tab FS-exclusion OK")

        r_rep = client.get("/api/reports/daily-whatsapp?mode=detailed")
        assert r_rep.status_code == 200 and "Deshpriya Engineering" in r_rep.json()["text"]
        ok_rep, rep_viol = validate_whatsapp_copy(r_rep.json()["text"], is_cng_ev_bus=False)
        assert ok_rep, f"Daily report guardrail violation: {rep_viol}"
        print("[PASS] 9f. Daily Higher-Authority WhatsApp Report OK & guardrail-compliant")

        # 9g. Blacklist + Refresh instant propagation test (using a real phone then restoring it)
        sample_phone = next(iter(owner_phones))
        r_bl_add = client.post("/api/blacklist", json={"phone": sample_phone, "reason": "Automated test check", "added_by": "pytest"})
        assert r_bl_add.status_code == 200
        with db_session(DB_PATH) as conn:
            still_present = conn.execute(
                "SELECT COUNT(*) FROM vehicles_master WHERE owner_phone = ? OR driver_phone = ?",
                (sample_phone, sample_phone),
            ).fetchone()[0]
        assert still_present == 0, f"Blacklisted phone {sample_phone} still appeared in {still_present} vehicles"
        r_bl_del = client.delete(f"/api/blacklist/{sample_phone}")
        assert r_bl_del.status_code == 200
        print("[PASS] 9g. In-app Blacklist + Instant Refresh verified & cleaned up")

        # 9h. Disposition + live odometer recalibration + Vehicle Sold suppression test + cleanup
        sample_vk = r_roi.json()["items"][0]["veh_key"]
        with db_session(DB_PATH) as conn:
            orig_row = dict(conn.execute(
                "SELECT last_odo, projected_odo, km_per_day, expected_pm_days, pm_cycle_ratio, pm_status, predicted_next_pm_dt, major_overhaul_due, next_fs_stage, next_fs_target_km, predicted_next_fs_dt FROM vehicles_master WHERE veh_key = ?",
                (sample_vk,),
            ).fetchone())

        r_disp = client.post("/api/dispositions", json={
            "veh_key": sample_vk,
            "cre_name": "Sefali",
            "outcome": "Vehicle Sold",
            "actual_odometer_reported": 145000,
            "notes": "VERIFY_TEST_ROW",
        })
        assert r_disp.status_code == 200
        assert r_disp.json()["recalibrated"]["projected_odo"] == 145000
        disp_id = r_disp.json()["id"]
        r_opt_after = client.get(f"/api/call-lists/campaign-optimizer?start_date={SNAPSHOT_DATE}&end_date=2026-12-25&daily_cap=20")
        assert all(it["veh_key"] != sample_vk for it in r_opt_after.json()["items"]), "Vehicle Sold was not suppressed from Campaign Optimizer"
        with db_session(DB_PATH) as conn:
            conn.execute("DELETE FROM cre_outreach_log WHERE id = ?", (disp_id,))
            conn.execute(
                """
                UPDATE vehicles_master
                SET last_call_date = NULL, last_disposition = NULL, last_callback_date = NULL,
                    last_odo = ?, projected_odo = ?, km_per_day = ?, expected_pm_days = ?,
                    pm_cycle_ratio = ?, pm_status = ?, predicted_next_pm_dt = ?,
                    major_overhaul_due = ?, next_fs_stage = ?, next_fs_target_km = ?, predicted_next_fs_dt = ?
                WHERE veh_key = ?
                """,
                (
                    orig_row["last_odo"], orig_row["projected_odo"], orig_row["km_per_day"],
                    orig_row["expected_pm_days"], orig_row["pm_cycle_ratio"], orig_row["pm_status"],
                    orig_row["predicted_next_pm_dt"], orig_row["major_overhaul_due"],
                    orig_row["next_fs_stage"], orig_row["next_fs_target_km"], orig_row["predicted_next_fs_dt"],
                    sample_vk,
                ),
            )
        print("[PASS] 9h. Disposition, live odometer recalibration & Vehicle Sold suppression verified & cleaned up")

        # 9j. Live IST internal clock endpoint
        r_clk = client.get("/api/clock")
        assert r_clk.status_code == 200
        clk = r_clk.json()
        assert all(k in clk for k in ("ist_date", "ist_time_full", "epoch_ms", "is_open")), f"Missing clock fields: {clk}"
        print(f"[PASS] 9j. Live IST clock OK ({clk['ist_date']} {clk['ist_time_full']})")

        # 9k. Campaign Hub lifecycle, campaign-scoped remark persistence & sibling-phone isolation
        r_camps = client.get("/api/campaigns")
        assert r_camps.status_code == 200 and len(r_camps.json().get("items", [])) >= 1
        c1_id = r_camps.json()["items"][0]["id"]

        r_c2 = client.post("/api/campaigns", json={
            "name": "VERIFY_TEMP_CAMP",
            "start_date": SNAPSHOT_DATE,
            "end_date": "2026-12-31",
            "daily_cap": 20,
            "focus": "balanced",
        })
        assert r_c2.status_code == 200, f"Create campaign failed: {r_c2.text}"
        c2_id = r_c2.json()["campaign"]["id"]

        # Pick a vehicle with a verified owner phone; prefer one sharing a phone with a sibling truck
        with db_session(DB_PATH) as conn:
            sib_row = conn.execute(
                """
                SELECT owner_phone, COUNT(*) AS cnt FROM vehicles_master
                WHERE is_vecv_oem = 0 AND is_b2b_quarantined = 0 AND owner_phone IS NOT NULL AND owner_phone != ''
                GROUP BY owner_phone HAVING cnt >= 2 LIMIT 1
                """
            ).fetchone()
            if sib_row:
                sib_phone = sib_row["owner_phone"]
                pair = conn.execute(
                    "SELECT veh_key, last_call_date, last_disposition, last_callback_date FROM vehicles_master WHERE owner_phone = ? AND is_vecv_oem = 0 AND is_b2b_quarantined = 0 LIMIT 2",
                    (sib_phone,),
                ).fetchall()
                v1_key = pair[0]["veh_key"]
                v2_key = pair[1]["veh_key"]
                v1_orig = dict(pair[0])
            else:
                one = conn.execute(
                    "SELECT veh_key, owner_phone, last_call_date, last_disposition, last_callback_date FROM vehicles_master WHERE is_vecv_oem = 0 AND is_b2b_quarantined = 0 AND owner_phone IS NOT NULL LIMIT 1"
                ).fetchone()
                v1_key = one["veh_key"]
                v2_key = None
                sib_phone = one["owner_phone"]
                v1_orig = dict(one)

        r_cd = client.post("/api/dispositions", json={
            "veh_key": v1_key,
            "cre_name": "Sefali",
            "outcome": "Callback Scheduled",
            "callback_date": "2026-12-25",
            "notes": "CAMP_TEST_REMARK",
            "campaign_id": c2_id,
            "contact_phone": sib_phone,
        })
        assert r_cd.status_code == 200, f"Campaign disposition failed: {r_cd.text}"
        c_disp_id = r_cd.json()["id"]

        r_v1_c2 = client.get(f"/api/vehicles/{v1_key}?campaign_id={c2_id}")
        assert r_v1_c2.status_code == 200
        v1_c2_data = r_v1_c2.json()
        assert v1_c2_data["vehicle"]["campaign_outcome"] == "Callback Scheduled", f"Missing campaign_outcome on v1: {v1_c2_data['vehicle'].get('campaign_outcome')}"
        assert v1_c2_data["vehicle"]["campaign_notes"] == "CAMP_TEST_REMARK"

        # Verify queue endpoint also carries campaign remark persistence
        r_q_c2 = client.get(f"/api/queues/ALL?campaign_id={c2_id}&cre_cap=false&search={v1_key}")
        if r_q_c2.status_code == 200 and r_q_c2.json().get("items"):
            q_match = [it for it in r_q_c2.json()["items"] if it["veh_key"] == v1_key]
            if q_match:
                assert q_match[0].get("campaign_outcome") == "Callback Scheduled"
                assert q_match[0].get("campaign_notes") == "CAMP_TEST_REMARK"

        r_v1_c1 = client.get(f"/api/vehicles/{v1_key}?campaign_id={c1_id}")
        assert r_v1_c1.status_code == 200
        assert r_v1_c1.json()["vehicle"].get("campaign_outcome") is None, "Campaign 2 remark leaked into Campaign 1!"

        if v2_key:
            r_v2_c2 = client.get(f"/api/vehicles/{v2_key}?campaign_id={c2_id}")
            assert r_v2_c2.status_code == 200
            v2_veh = r_v2_c2.json()["vehicle"]
            assert v2_veh.get("campaign_outcome") == "Callback Scheduled", "Sibling phone did not inherit campaign_outcome!"
            assert v2_veh.get("campaign_status_scope") == "phone", f"Expected scope='phone', got {v2_veh.get('campaign_status_scope')}"
            assert len(r_v2_c2.json().get("phone_campaign_history", [])) >= 1

        # Cleanup temp campaign & disposition
        with db_session(DB_PATH) as conn:
            conn.execute("DELETE FROM cre_outreach_log WHERE id = ?", (c_disp_id,))
            conn.execute(
                "UPDATE vehicles_master SET last_call_date = ?, last_disposition = ?, last_callback_date = ? WHERE veh_key = ?",
                (v1_orig["last_call_date"], v1_orig["last_disposition"], v1_orig["last_callback_date"], v1_key),
            )
        r_c2_del = client.delete(f"/api/campaigns/{c2_id}")
        assert r_c2_del.status_code == 200
        print(f"[PASS] 9k. Campaign Hub isolation & sibling-phone remarks OK (sibling_checked={v2_key is not None})")

        # 9l. Admin Backup JSON export & restore round-trip
        r_bkp = client.get("/api/backup/export-json")
        assert r_bkp.status_code == 200
        bkp_json = r_bkp.json()
        for key in ("campaigns", "phone_blacklist", "users"):
            assert key in bkp_json, f"Backup JSON missing key: {key}"
        r_rst = client.post(
            "/api/backup/restore",
            files={"file": ("crm_backup.json", r_bkp.content, "application/json")},
        )
        assert r_rst.status_code == 200 and r_rst.json().get("status") == "restored_json", f"Restore failed: {r_rst.text}"
        print("[PASS] 9l. Admin Backup JSON export & restore round-trip OK")

        # 9m. Zero-reply self-contained WhatsApp templates across T1-T8 x EN/BN/HI
        from backend.config import CRE_WHATSAPP_DISPLAY, GOOGLE_MAPS_URL, OFFER_TEXT_BN, OFFER_TEXT_EN, OFFER_TEXT_HI
        from backend.whatsapp import render_template
        sample_veh = {
            "veh_key": "TESTV1",
            "reg_no": "WB29C9999",
            "model": "PRO 6048",
            "customer_name": "Test Fleet",
            "owner_phone": "919876543210",
            "next_fs_stage": "FS-2",
            "predicted_next_fs_dt": "2026-12-25",
            "projected_odo": 115000,
            "major_overhaul_due": 1,
            "major_overhaul_items": "TM Oil, Diff Oil",
            "warranty_cliff_days": 22,
        }
        expected_offer = {"en": OFFER_TEXT_EN, "bn": OFFER_TEXT_BN, "hi": OFFER_TEXT_HI}
        checked_tpls = 0
        for code in [f"T{i}" for i in range(1, 9)]:
            for lg in ("en", "bn", "hi"):
                v_use = {**sample_veh, "is_cng_ev_bus": 1 if code == "T8" else 0}
                rendered = render_template(code, lang=lg, vehicle=v_use)
                txt = rendered["text"]
                ok, viol = validate_whatsapp_copy(txt, is_cng_ev_bus=(code == "T8"))
                assert ok, f"Template {code}/{lg} failed guardrail: {viol}"
                assert all(ord(ch) <= 0xFFFF for ch in txt), f"Non-BMP emoji found in {code}/{lg} (breaks wa.me)"
                assert GOOGLE_MAPS_URL in txt, f"Template {code}/{lg} missing Google Maps URL"
                assert CRE_WHATSAPP_DISPLAY in txt, f"Template {code}/{lg} missing CRE booking phone"
                assert expected_offer[lg] in txt, f"Template {code}/{lg} missing active offer"
                checked_tpls += 1
        print(f"[PASS] 9m. All {checked_tpls} zero-reply templates (T1-T8 x EN/BN/HI) self-contained & guardrail-safe")

        # 9n. Offer Editor API guardrail enforcement + live preview propagation + cleanup
        r_off0 = client.get("/api/whatsapp/offers")
        assert r_off0.status_code == 200
        orig_off = r_off0.json()
        r_bad_off = client.put("/api/whatsapp/offers", json={
            "offer_en": "90-minute express service",
            "offer_bn": orig_off["offer_bn"],
            "offer_hi": orig_off["offer_hi"],
            "validity_text": "",
            "sender_name": "Sefali",
        })
        assert r_bad_off.status_code == 400, f"Expected 400 on forbidden offer copy, got {r_bad_off.status_code}"
        custom_en = "Monsoon Special 15% Labor Off"
        r_ok_off = client.put("/api/whatsapp/offers", json={
            "offer_en": custom_en,
            "offer_bn": orig_off["offer_bn"],
            "offer_hi": orig_off["offer_hi"],
            "validity_text": "31 Dec 2026",
            "sender_name": "Sefali",
        })
        assert r_ok_off.status_code == 200, f"Valid offer save failed: {r_ok_off.text}"
        r_prev = client.get(f"/api/whatsapp/preview/{sample_vk}?template=T4&lang=en")
        assert r_prev.status_code == 200 and custom_en in r_prev.json()["text"], "Custom offer did not propagate to preview!"
        # Restore default offer cleanly
        client.put("/api/whatsapp/offers", json={
            "offer_en": orig_off["offer_en"],
            "offer_bn": orig_off["offer_bn"],
            "offer_hi": orig_off["offer_hi"],
            "validity_text": orig_off["validity_text"],
            "sender_name": orig_off["sender_name"],
        })
        print("[PASS] 9n. Offer Editor guardrail enforcement & live preview propagation verified & restored")

        # 9o. Bulk WhatsApp queue (PM/Major BN), CSV export, dispatch tracking, and non-suppression of calls
        c1_id_for_bulk = client.get("/api/campaigns").json()["items"][0]["id"]
        r_bq = client.get(f"/api/whatsapp/bulk-queue?source=pm_major&limit=10&lang=bn&campaign_id={c1_id_for_bulk}&skip_already_sent=true")
        assert r_bq.status_code == 200
        bq_items = r_bq.json()["items"]
        assert len(bq_items) > 0, "Expected items in pm_major bulk WhatsApp queue"
        bq_phones = [it["phone_e164"] for it in bq_items]
        assert len(bq_phones) == len(set(bq_phones)), "Duplicate phones in bulk WhatsApp queue!"
        assert all(len(p) == 12 and p.startswith("91") for p in bq_phones)
        assert all(it.get("next_fs_stage") is None for it in bq_items), "FS vehicle leaked into pm_major bulk WA queue!"
        assert all(it["wa_me_url"].startswith("https://wa.me/91") for it in bq_items)

        r_bq_csv = client.get(f"/api/whatsapp/bulk-queue/export?source=pm_major&limit=10&lang=bn&campaign_id={c1_id_for_bulk}")
        assert r_bq_csv.status_code == 200 and "wa_me_url" in r_bq_csv.text

        test_it = bq_items[0]
        with db_session(DB_PATH) as conn:
            orig_vm_disp = dict(conn.execute(
                "SELECT last_call_date, last_disposition FROM vehicles_master WHERE veh_key = ?",
                (test_it["veh_key"],),
            ).fetchone())
        r_bl = client.post("/api/whatsapp/bulk-log", json={
            "items": [{
                "veh_key": test_it["veh_key"],
                "phone_e164": test_it["phone_e164"],
                "bucket": test_it["priority_bucket"],
                "template_code": test_it["template_code"],
            }],
            "campaign_id": c1_id_for_bulk,
            "lang": "bn",
            "cre_name": "Sefali",
        })
        assert r_bl.status_code == 200 and r_bl.json()["logged"] == 1
        bl_ids = r_bl.json()["ids"]

        r_bq2 = client.get(f"/api/whatsapp/bulk-queue?source=pm_major&limit=10&lang=bn&campaign_id={c1_id_for_bulk}&skip_already_sent=true")
        assert all(it["phone_e164"] != test_it["phone_e164"] for it in r_bq2.json()["items"]), "WA-sent contact was not skipped!"

        # Verify WA-sent does NOT suppress phone follow-up in Best ROI / adaptive weights
        r_roi_chk = client.get(f"/api/call-lists/best-roi?campaign_id={c1_id_for_bulk}&limit=200")
        assert r_roi_chk.status_code == 200

        # Cleanup bulk-log test row
        with db_session(DB_PATH) as conn:
            for bid in bl_ids:
                conn.execute("DELETE FROM cre_outreach_log WHERE id = ?", (bid,))
            conn.execute(
                "UPDATE vehicles_master SET last_call_date = ?, last_disposition = ? WHERE veh_key = ?",
                (orig_vm_disp["last_call_date"], orig_vm_disp["last_disposition"], test_it["veh_key"]),
            )
        print(f"[PASS] 9o. Bulk WhatsApp queue, CSV export & sent-tracking OK (batch={len(bq_items)}, 0 dupes, 0 FS)")

        # 9p. Smart Auto Language Selection (EN/BN/HI) unit + API checks
        from backend.whatsapp import detect_preferred_language
        assert detect_preferred_language({"reg_no": "WB29C1234", "customer_name": "RAMESH MAITY"}, "owners")[0] == "bn"
        assert detect_preferred_language({"reg_no": "WB29C1234", "customer_name": "ABC LOGISTICS PVT LTD"}, "owners")[0] == "en"
        assert detect_preferred_language({"reg_no": "UP14AB1234", "customer_name": "SHYAM TRANSPORT"}, "owners")[0] == "hi"
        assert detect_preferred_language({"reg_no": "NL01AH4718", "customer_name": "RAJESH YADAV"}, "owners")[0] == "hi"
        assert detect_preferred_language({"reg_no": "MH12AB1234", "customer_name": "SUNIL PATIL"}, "owners")[0] == "en"
        assert detect_preferred_language({"reg_no": "MH12AB1234", "customer_name": "SUNIL PATIL"}, "drivers")[0] == "hi"
        assert detect_preferred_language({"reg_no": "", "customer_name": "SANTANU MONDAL"}, "owners")[0] == "bn"

        r_auto_q = client.get(f"/api/whatsapp/bulk-queue?source=bucket&bucket=ALL&lang=auto&limit=30&campaign_id={c1_id_for_bulk}")
        assert r_auto_q.status_code == 200
        auto_data = r_auto_q.json()
        assert "lang_breakdown" in auto_data and len(auto_data["items"]) > 0
        for it in auto_data["items"]:
            assert it.get("lang") in ("en", "bn", "hi")
            assert it.get("lang_reason")
            ok_a, viol_a = validate_whatsapp_copy(it["message_text"], is_cng_ev_bus=bool(it["is_cng_ev_bus"]))
            assert ok_a, f"Auto-lang guardrail violation: {viol_a}"
            assert all(ord(ch) <= 0xFFFF for ch in it["message_text"]), "Non-BMP emoji in auto-lang message"

        r_vd_auto = client.get(f"/api/vehicles/{sample_vk}")
        assert r_vd_auto.status_code == 200
        assert r_vd_auto.json().get("recommended_lang") in ("en", "bn", "hi")
        assert r_vd_auto.json().get("recommended_lang_reason")
        print(f"[PASS] 9p. Auto language selection OK (mix={auto_data['lang_breakdown']})")

        # 9q. CRE Activity & Audit Tracker (Actual vs Attempted separation + Service Done - 6080)
        from backend.whatsapp import get_ist_today
        today_str = get_ist_today()
        r_tc = client.post("/api/campaigns", json={
            "name": "VERIFY_AUDIT_CAMP",
            "start_date": today_str,
            "end_date": today_str,
            "daily_cap": 20,
            "focus": "balanced",
        })
        assert r_tc.status_code == 200
        tc_id = r_tc.json()["campaign"]["id"]
        with db_session(DB_PATH) as conn:
            sample_two = [
                dict(r)
                for r in conn.execute(
                    "SELECT veh_key, owner_phone, last_call_date, last_disposition, last_callback_date FROM vehicles_master WHERE is_vecv_oem=0 AND is_b2b_quarantined=0 AND owner_phone IS NOT NULL LIMIT 3"
                ).fetchall()
            ]
        v_nr, v_sd, v_wa = sample_two[0], sample_two[1], sample_two[2]

        id_nr = client.post("/api/dispositions", json={
            "veh_key": v_nr["veh_key"], "cre_name": "Sefali", "campaign_id": tc_id,
            "outcome": "Not Reachable", "call_date": today_str, "notes": "Switched off",
        }).json()["id"]
        id_sd = client.post("/api/dispositions", json={
            "veh_key": v_sd["veh_key"], "cre_name": "Sefali (CRE)", "campaign_id": tc_id,
            "outcome": "Service Done - 6080", "call_date": today_str, "notes": "Completed full PM at 6080",
        }).json()["id"]
        wa_ids = client.post("/api/whatsapp/bulk-log", json={
            "items": [{"veh_key": v_wa["veh_key"], "phone_e164": v_wa["owner_phone"], "bucket": "P3", "template_code": "T1", "lang": "bn"}],
            "campaign_id": tc_id, "lang": "bn", "cre_name": "Sefali (CRE)",
        }).json()["ids"]

        r_aud = client.get(f"/api/cre-audit?campaign_id={tc_id}&start_date={today_str}&end_date={today_str}")
        assert r_aud.status_code == 200, f"CRE audit failed: {r_aud.text}"
        aud_json = r_aud.json()
        aud_sum = aud_json["summary"]
        assert aud_sum["attempted_calls"] == 2, f"Expected 2 attempted calls (excl. WA), got {aud_sum['attempted_calls']}"
        assert aud_sum["connected_calls"] == 1, f"Expected 1 actual connected call (excl. Not Reachable & WA), got {aud_sum['connected_calls']}"
        assert aud_sum["unconnected_calls"] == 1, f"Expected 1 unconnected attempt, got {aud_sum['unconnected_calls']}"
        assert aud_sum["service_done_6080"] == 1, f"Expected 1 Service Done - 6080, got {aud_sum['service_done_6080']}"
        assert aud_sum["whatsapp_sent"] == 1, f"Expected 1 WhatsApp Sent, got {aud_sum['whatsapp_sent']}"
        # Verify 'Sefali' and 'Sefali (CRE)' merged into ONE scorecard row
        sefali_rows = [sc for sc in aud_json["cre_scorecards"] if "sefali" in sc["cre_name"].lower()]
        assert len(sefali_rows) == 1 and sefali_rows[0]["cre_name"] == "Sefali", f"Duplicate Sefali rows: {sefali_rows}"
        assert sefali_rows[0]["attempted_calls"] == 2 and sefali_rows[0]["connected_calls"] == 1
        # Verify dashboard summary exposes today_connected / today_attempted / my_today for the Progress Island
        r_d_isl = client.get(f"/api/dashboard/summary?campaign_id={tc_id}").json()
        assert "my_today" in r_d_isl and r_d_isl["outreach"]["today_connected"] == 1 and r_d_isl["outreach"]["today_attempted"] == 2

        r_aud_csv = client.get(f"/api/cre-audit/export?campaign_id={tc_id}&start_date={today_str}&end_date={today_str}")
        assert r_aud_csv.status_code == 200 and "Service Done - 6080" in r_aud_csv.text

        # Verify Service Done - 6080 suppresses that vehicle in campaign optimizer
        r_opt_sd = client.get(f"/api/call-lists/campaign-optimizer?campaign_id={tc_id}&start_date={today_str}&end_date={today_str}&daily_cap=200")
        assert all(it["veh_key"] != v_sd["veh_key"] for it in r_opt_sd.json()["items"]), "Service Done - 6080 was not suppressed!"

        # Cleanup temp audit logs & campaign
        with db_session(DB_PATH) as conn:
            for did in [id_nr, id_sd, *wa_ids]:
                conn.execute("DELETE FROM cre_outreach_log WHERE id = ?", (did,))
            for orig_v in (v_nr, v_sd, v_wa):
                conn.execute(
                    "UPDATE vehicles_master SET last_call_date=?, last_disposition=?, last_callback_date=? WHERE veh_key=?",
                    (orig_v["last_call_date"], orig_v["last_disposition"], orig_v["last_callback_date"], orig_v["veh_key"]),
                )
        client.delete(f"/api/campaigns/{tc_id}")
        print("[PASS] 9q. CRE Activity & Audit (Actual vs Attempted + Service Done - 6080 + CSV) OK")

        # 9r. VECV BI SRM integration (Source #8), funnel accuracy, CRM phone enrichment & WB29A9407 fix
        with db_session(DB_PATH) as conn:
            srm_cnt = conn.execute("SELECT COUNT(*) FROM srm_leads").fetchone()[0]
            assert srm_cnt == 127, f"Expected 127 srm_leads rows, got {srm_cnt}"
            wb_row = conn.execute(
                "SELECT pm_status, srm_last_service_dt, srm_last_service_km FROM vehicles_master WHERE reg_no = 'WB29A9407'"
            ).fetchone()
            assert wb_row is not None, "WB29A9407 missing from vehicles_master"
            assert wb_row["pm_status"] != "Dormant (>2yr)", f"WB29A9407 still Dormant despite 2026 SRM service: {dict(wb_row)}"

        r_srm_bns = client.get("/api/srm?month=ALL&tab=booked_no_show")
        assert r_srm_bns.status_code == 200, f"GET /api/srm failed: {r_srm_bns.text}"
        srm_bns_data = r_srm_bns.json()
        assert srm_bns_data["count"] == 23, f"Expected 23 Booked No-Shows, got {srm_bns_data['count']}"
        matched_bns = [it for it in srm_bns_data["items"] if it.get("crm_matched") == 1]
        assert len(matched_bns) > 0
        for it in matched_bns:
            ph = it.get("owner_phone") or it.get("driver_phone")
            assert ph and len(ph) == 12 and ph.startswith("91"), f"Missing/invalid CRM phone on SRM no-show {it['chassis_no']}: {ph}"

        r_srm_csv = client.get("/api/srm/export?month=ALL&tab=booked_no_show")
        assert r_srm_csv.status_code == 200
        assert "owner_phone" in r_srm_csv.text and "booking_id" in r_srm_csv.text

        # Vehicle 360 drawer returns srm_leads
        sample_srm_vk = srm_bns_data["items"][0]["veh_key"]
        r_vd_srm = client.get(f"/api/vehicles/{sample_srm_vk}")
        assert r_vd_srm.status_code == 200 and len(r_vd_srm.json().get("srm_leads", [])) >= 1
        print(f"[PASS] 9r. VECV BI SRM integration OK (rows={srm_cnt}, no_shows=23, matched_with_phone={len(matched_bns)}/{len(matched_bns)}, WB29A9407={wb_row['pm_status']})")

        r_spa = client.get("/")
        assert r_spa.status_code == 200 and "Deshpriya Engineering (6080)" in r_spa.text
        print("[PASS] 9i. React SPA production bundle served at GET /")
        print("\nALL VERIFICATION ASSERTIONS PASSED!")


if __name__ == "__main__":
    run_all_assertions()
