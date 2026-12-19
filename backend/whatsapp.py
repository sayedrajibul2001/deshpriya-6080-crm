"""WhatsApp template compliance engine, Owner/Driver CSV exports, and Daily Authority Report."""
import csv
import io
import sqlite3
from datetime import datetime, timezone, timedelta
from typing import Any
from urllib.parse import quote

from backend.config import (
    ADBLUE_DEF_REGEX,
    BRAND_BN,
    BRAND_EN,
    BRAND_HI,
    CRE_WHATSAPP,
    CRE_WHATSAPP_DISPLAY,
    FORBIDDEN_COPY_SUBSTRINGS,
    FORBIDDEN_PIN_REGEX,
    GOOGLE_MAPS_URL,
    HELPLINE_DISPLAY,
    IST_OUTREACH_END_HOUR,
    IST_OUTREACH_START_HOUR,
    LOCATION_ANCHOR_BN,
    LOCATION_ANCHOR_EN,
    LOCATION_ANCHOR_HI,
    OFFER_TEXT_BN,
    OFFER_TEXT_EN,
    OFFER_TEXT_HI,
)

IST_TZ = timezone(timedelta(hours=5, minutes=30))


def get_ist_now() -> datetime:
    """Return current datetime in Asia/Kolkata (IST)."""
    return datetime.now(IST_TZ)


def get_ist_today() -> str:
    """Return current IST calendar date as YYYY-MM-DD."""
    return get_ist_now().strftime("%Y-%m-%d")


def get_ist_lock_status() -> dict[str, Any]:
    """Return live IST clock metadata and 09:00-20:00 outreach lock status."""
    now = get_ist_now()
    allowed = IST_OUTREACH_START_HOUR <= now.hour < IST_OUTREACH_END_HOUR
    return {
        "ist_date": now.strftime("%Y-%m-%d"),
        "ist_time": now.strftime("%Y-%m-%d %H:%M IST"),
        "ist_time_full": now.strftime("%d %b %Y • %I:%M:%S %p IST"),
        "ist_iso": now.isoformat(),
        "epoch_ms": int(now.timestamp() * 1000),
        "hour": now.hour,
        "window": f"{IST_OUTREACH_START_HOUR:02d}:00-{IST_OUTREACH_END_HOUR:02d}:00 IST",
        "is_open": allowed,
        "status_label": "OPEN FOR OUTREACH" if allowed else "OUTREACH LOCKED (Outside 09:00-20:00 IST)",
    }


def validate_whatsapp_copy(text: str, is_cng_ev_bus: bool = False) -> tuple[bool, list[str]]:
    """Enforce all Section 1 & Section 7 copywriting and CNG/EV/Bus zero-AdBlue guardrails."""
    violations: list[str] = []
    lower = text.lower()
    for token in FORBIDDEN_COPY_SUBSTRINGS:
        if token in lower:
            violations.append(f"Forbidden term '{token}' found in copy.")
    m = FORBIDDEN_PIN_REGEX.search(text)
    if m:
        violations.append(f"Forbidden word '{m.group(1)}' found in copy.")
    if is_cng_ev_bus and ADBLUE_DEF_REGEX.search(text):
        violations.append("AdBlue/DEF mention found in CNG/EV/Bus message (must use T8).")
    return len(violations) == 0, violations


def render_template(
    template_code: str,
    lang: str = "en",
    vehicle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render a calm, dignified, guardrail-compliant WhatsApp message for T1-T8."""
    v = vehicle or {}
    is_ceb = bool(v.get("is_cng_ev_bus"))
    code = "T8" if is_ceb else (template_code or "T1").upper()
    if code not in {f"T{i}" for i in range(1, 9)}:
        code = "T1"

    reg = v.get("reg_no") or v.get("chassis_no") or "your Eicher vehicle"
    model = v.get("model") or "Eicher"
    cust = v.get("customer_name") or "Sir/Ma'am"
    next_fs = v.get("next_fs_stage") or "Free Service"
    est_km = int(v.get("projected_odo") or 0)
    km_str = f"{est_km:,} km" if est_km > 0 else "current mileage"

    if lang == "bn":
        if code == "T4":
            text = (
                f"নমস্কার {cust}, আমি শেফালী বলছি — {BRAND_BN} ({LOCATION_ANCHOR_BN}) থেকে।\n"
                f"আপনার {model} ({reg}) সম্প্রতি NH-116 হাইওয়ের কাছাকাছি চলাচল করছে দেখলাম।\n"
                f"রুটিন চেকআপ বা সার্ভিসিংয়ের প্রয়োজন হলে আমাদের জানাবেন — বিস্তারিত ম্যাপ লোকেশন ও সার্ভিস অফার পাঠিয়ে দেব।"
            )
        elif code == "T5":
            text = (
                f"ধন্যবাদ {cust}। আমাদের ওয়ার্কশপ: {BRAND_BN}, {LOCATION_ANCHOR_BN}।\n"
                f"Google Maps লোকেশন: {GOOGLE_MAPS_URL}\n"
                f"আপনার গাড়ি {reg}-এর জন্য বিশেষ সুবিধা: {OFFER_TEXT_BN}।\n"
                f"সার্ভিস বুকিং: {CRE_WHATSAPP_DISPLAY} | ২৪×৭ হাইওয়ে ব্রেকডাউন: {HELPLINE_DISPLAY}"
            )
        elif code == "T8":
            text = (
                f"নমস্কার {cust}, {BRAND_BN} ({LOCATION_ANCHOR_BN}) থেকে।\n"
                f"আপনার CNG/EV/বাস গাড়ি {model} ({reg})-এর নির্ধারিত মেইনটেন্যান্স ও সেফটি চেকআপের সময় হয়েছে।\n"
                f"অফার: {OFFER_TEXT_BN}।\n"
                f"Google Maps লোকেশন: {GOOGLE_MAPS_URL}\n"
                f"বুকিং: {CRE_WHATSAPP_DISPLAY} | ব্রেকডাউন হেল্পলাইন: {HELPLINE_DISPLAY}"
            )
        elif code == "T2":
            text = (
                f"নমস্কার {cust}, {BRAND_BN} থেকে বলছি।\n"
                f"আপনি সম্প্রতি আমাদের তালিবাতা কাউন্টার থেকে জেনুইন পার্টস নিয়েছেন — ধন্যবাদ।\n"
                f"আমাদের প্রশিক্ষিত টেকনিশিয়ান দিয়ে ওয়ার্কশপ বে-তে সার্ভিস করালে পাচ্ছেন: {OFFER_TEXT_BN}।\n"
                f"Google Maps লোকেশন: {GOOGLE_MAPS_URL} | বুকিং: {CRE_WHATSAPP_DISPLAY}"
            )
        elif code == "T3":
            text = (
                f"নমস্কার {cust}, {BRAND_BN} ({LOCATION_ANCHOR_BN}) থেকে।\n"
                f"আপনার {model} ({reg})-এর {next_fs} এখন আসন্ন। ওয়ারেন্টি সুরক্ষিত রাখতে সময়মতো ফ্রি সার্ভিস করিয়ে নিন।\n"
                f"সঙ্গে পাচ্ছেন: {OFFER_TEXT_BN}।\n"
                f"Google Maps লোকেশন: {GOOGLE_MAPS_URL} | বুকিং: {CRE_WHATSAPP_DISPLAY}"
            )
        else:
            text = (
                f"নমস্কার {cust}, {BRAND_BN} ({LOCATION_ANCHOR_BN}) থেকে।\n"
                f"আপনার {model} ({reg}) (~{km_str}) এখন প্রিভেন্টিভ মেইনটেন্যান্স (PM) চেকআপের জন্য উপযুক্ত সময়ে রয়েছে।\n"
                f"অফার: {OFFER_TEXT_BN}।\n"
                f"Google Maps লোকেশন: {GOOGLE_MAPS_URL}\n"
                f"স্লট বুকিং: {CRE_WHATSAPP_DISPLAY} | ২৪×৭ হেল্পলাইন: {HELPLINE_DISPLAY}"
            )
    elif lang == "hi":
        if code == "T4":
            text = (
                f"नमस्ते {cust}, {BRAND_HI} ({LOCATION_ANCHOR_HI}) से शेफाली बात कर रही हूँ।\n"
                f"आपकी गाड़ी {model} ({reg}) NH-116 कॉरिडोर के पास चल रही है।\n"
                f"यदि रूटीन चेकअप या सर्विस की आवश्यकता हो तो कृपया बताएं, हम आपको मैप लोकेशन और सर्विस ऑफर भेज देंगे।"
            )
        elif code == "T5":
            text = (
                f"धन्यवाद {cust}। वर्कशॉप: {BRAND_HI}, {LOCATION_ANCHOR_HI}।\n"
                f"Google Maps मैप लोकेशन: {GOOGLE_MAPS_URL}\n"
                f"गाड़ी {reg} के लिए विशेष सुविधा: {OFFER_TEXT_HI}।\n"
                f"बुकिंग व्हाट्सएप: {CRE_WHATSAPP_DISPLAY} | 24×7 हेल्पलाइन: {HELPLINE_DISPLAY}"
            )
        elif code == "T8":
            text = (
                f"नमस्ते {cust}, {BRAND_HI} ({LOCATION_ANCHOR_HI}) से।\n"
                f"आपकी CNG/EV/बस गाड़ी {model} ({reg}) की नियमित मेंटेनेंस और सेफ्टी जांच का समय हो गया है।\n"
                f"ऑफर: {OFFER_TEXT_HI}।\n"
                f"Google Maps मैप लोकेशन: {GOOGLE_MAPS_URL}\n"
                f"बुकिंग: {CRE_WHATSAPP_DISPLAY} | 24×7 हेल्पलाइन: {HELPLINE_DISPLAY}"
            )
        elif code == "T2":
            text = (
                f"नमस्ते {cust}, {BRAND_HI} ({LOCATION_ANCHOR_HI}) से।\n"
                f"हमारे काउंटर से असली ईचर पार्ट्स लेने के लिए धन्यवाद। हमारी वर्कशॉप बे में फिटिंग और चेकअप पर पाएं: {OFFER_TEXT_HI}।\n"
                f"Google Maps मैप लोकेशन: {GOOGLE_MAPS_URL} | बुकिंग: {CRE_WHATSAPP_DISPLAY}"
            )
        elif code == "T3":
            text = (
                f"नमस्ते {cust}, {BRAND_HI} ({LOCATION_ANCHOR_HI}) से।\n"
                f"आपकी {model} ({reg}) की {next_fs} ड्यू हो रही है। वारंटी सुरक्षित रखने के लिए समय पर सर्विस कराएं।\n"
                f"साथ में लाभ: {OFFER_TEXT_HI}।\n"
                f"Google Maps मैप लोकेशन: {GOOGLE_MAPS_URL} | बुकिंग: {CRE_WHATSAPP_DISPLAY}"
            )
        else:
            text = (
                f"नमस्ते {cust}, {BRAND_HI} ({LOCATION_ANCHOR_HI}) से।\n"
                f"आपकी {model} ({reg}) (~{km_str}) का प्रिवेंटिव मेंटेनेंस (PM) चेकअप ड्यू है।\n"
                f"विशेष लाभ: {OFFER_TEXT_HI}।\n"
                f"Google Maps मैप लोकेशन: {GOOGLE_MAPS_URL}\n"
                f"बुकिंग: {CRE_WHATSAPP_DISPLAY} | 24×7 हेल्पलाइन: {HELPLINE_DISPLAY}"
            )
    else:
        if code == "T4":
            text = (
                f"Namaskar {cust}, this is Sefali from {BRAND_EN}, {LOCATION_ANCHOR_EN}.\n"
                f"We noticed your {model} ({reg}) operating along the NH-116 corridor near Talivata.\n"
                f"Whenever your vehicle has a halt nearby, would you like us to share our Google Maps location and current service privilege?"
            )
        elif code == "T5":
            text = (
                f"Thank you, {cust}. Here are our workshop details for {BRAND_EN} ({LOCATION_ANCHOR_EN}):\n"
                f"Google Maps location: {GOOGLE_MAPS_URL}\n"
                f"Privilege for {reg}: {OFFER_TEXT_EN}.\n"
                f"Bay Booking / WhatsApp: {CRE_WHATSAPP_DISPLAY} | 24x7 NH-116 Breakdown Helpline: {HELPLINE_DISPLAY}"
            )
        elif code == "T8":
            text = (
                f"Namaskar {cust}, greeting from {BRAND_EN} ({LOCATION_ANCHOR_EN}).\n"
                f"Your CNG/EV/Bus unit {model} ({reg}) is due for scheduled preventive checkup and safety inspection.\n"
                f"Service privilege: {OFFER_TEXT_EN}.\n"
                f"Google Maps location: {GOOGLE_MAPS_URL}\n"
                f"Bay Booking: {CRE_WHATSAPP_DISPLAY} | 24x7 Breakdown Helpline: {HELPLINE_DISPLAY}"
            )
        elif code == "T2":
            text = (
                f"Namaskar {cust}, thank you for sourcing genuine Eicher parts from {BRAND_EN} ({LOCATION_ANCHOR_EN}).\n"
                f"For {reg}, our trained workshop technicians can complete your fitting and inspection with: {OFFER_TEXT_EN}.\n"
                f"Google Maps location: {GOOGLE_MAPS_URL} | Booking: {CRE_WHATSAPP_DISPLAY}"
            )
        elif code == "T3":
            text = (
                f"Namaskar {cust}, from {BRAND_EN} ({LOCATION_ANCHOR_EN}).\n"
                f"Your {model} ({reg}) is approaching its {next_fs} milestone. Completing it on schedule keeps your factory warranty intact.\n"
                f"Included offer: {OFFER_TEXT_EN}.\n"
                f"Google Maps location: {GOOGLE_MAPS_URL} | Bay Booking: {CRE_WHATSAPP_DISPLAY}"
            )
        elif code == "T6":
            text = (
                f"Namaskar {cust}, from {BRAND_EN} ({LOCATION_ANCHOR_EN}).\n"
                f"We saw a recent gate appointment request for {model} ({reg}) that could not be completed. Let us reserve a convenient bay slot for you.\n"
                f"Offer: {OFFER_TEXT_EN}.\n"
                f"Google Maps location: {GOOGLE_MAPS_URL} | Booking: {CRE_WHATSAPP_DISPLAY}"
            )
        elif code == "T7":
            text = (
                f"Namaskar {cust}, from {BRAND_EN} ({LOCATION_ANCHOR_EN}).\n"
                f"Your {model} ({reg}) is within 60 days of its OEM Warranty milestone. We recommend a preventive warranty inspection.\n"
                f"Privilege: {OFFER_TEXT_EN}.\n"
                f"Google Maps location: {GOOGLE_MAPS_URL} | Booking: {CRE_WHATSAPP_DISPLAY}"
            )
        else:  # T1 default PM / Overhaul
            text = (
                f"Namaskar {cust}, greeting from {BRAND_EN} ({LOCATION_ANCHOR_EN}).\n"
                f"Your {model} ({reg}) (~{km_str}) is in the scheduled Preventive Maintenance window.\n"
                f"Workshop privilege: {OFFER_TEXT_EN}.\n"
                f"Google Maps location: {GOOGLE_MAPS_URL}\n"
                f"Bay Booking: {CRE_WHATSAPP_DISPLAY} | 24x7 NH-116 Helpline: {HELPLINE_DISPLAY}"
            )

    ok, violations = validate_whatsapp_copy(text, is_cng_ev_bus=is_ceb)
    if not ok:
        raise ValueError(f"Guardrail violation in template {code}/{lang}: {violations}")

    phone = v.get("owner_phone") or v.get("driver_phone") or ""
    wa_url = f"https://wa.me/{phone}?text={quote(text)}" if phone else f"https://wa.me/?text={quote(text)}"
    return {
        "template_code": code,
        "lang": lang,
        "is_cng_ev_bus": is_ceb,
        "text": text,
        "wa_me_url": wa_url,
        "compliant": ok,
        "violations": violations,
    }


def build_whatsapp_export_rows(
    conn: sqlite3.Connection,
    queue_type: str = "owners",
    bucket: str | None = None,
    lang: str = "en",
) -> list[dict[str, Any]]:
    """Build Owner or Driver WhatsApp export rows with strict zero-overlap and T8 guardrails."""
    active_bl = {
        r["phone_e164"]
        for r in conn.execute("SELECT phone_e164 FROM phone_blacklist WHERE status='active'").fetchall()
    }

    where = [
        "is_vecv_oem = 0",
        "is_b2b_quarantined = 0",
        "priority_bucket IS NOT NULL",
        "(last_disposition IS NULL OR last_disposition != 'Vehicle Sold')",
    ]
    params: list[Any] = []
    if bucket and bucket.upper() != "ALL":
        where.append("priority_bucket = ?")
        params.append(bucket.upper())

    sql = f"""
        SELECT * FROM vehicles_master
        WHERE {' AND '.join(where)}
        ORDER BY priority_bucket ASC, priority_rank_score DESC
    """
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

    owner_phones_seen: set[str] = set()
    for r in rows:
        op = r.get("owner_phone")
        if op and op not in active_bl:
            owner_phones_seen.add(op)

    export_rows: list[dict[str, Any]] = []
    seen_target_phones: set[str] = set()

    for r in rows:
        if queue_type == "owners":
            phone = r.get("owner_phone")
        else:
            phone = r.get("driver_phone")
            # Owner always wins: never export a phone to driver queue if it exists anywhere in owner queue
            if phone and phone in owner_phones_seen:
                continue

        if not phone or phone in active_bl:
            continue
        if len(phone) != 12 or not phone.startswith("91"):
            continue
        if phone in seen_target_phones:
            continue
        seen_target_phones.add(phone)

        tpl_code = "T8" if r.get("is_cng_ev_bus") else (r.get("recommended_template") or "T1")
        rendered = render_template(tpl_code, lang=lang, vehicle=r)
        export_rows.append({
            "phone_e164": phone,
            "role": "OWNER" if queue_type == "owners" else "DRIVER",
            "priority_bucket": r.get("priority_bucket"),
            "template_code": rendered["template_code"],
            "is_cng_ev_bus": int(bool(r.get("is_cng_ev_bus"))),
            "veh_key": r.get("veh_key"),
            "chassis_no": r.get("chassis_no"),
            "reg_no": r.get("reg_no") or "",
            "customer_name": r.get("customer_name") or "",
            "model": r.get("model") or "",
            "days_25km_1y": r.get("days_25km_1y") or 0,
            "est_ticket_inr": round(r.get("est_ticket_inr") or 0),
            "message_text": rendered["text"],
        })

    return export_rows


def export_whatsapp_csv(
    conn: sqlite3.Connection,
    queue_type: str = "owners",
    bucket: str | None = None,
    lang: str = "en",
) -> str:
    """Serialize compliant WhatsApp export queue to CSV string."""
    rows = build_whatsapp_export_rows(conn, queue_type=queue_type, bucket=bucket, lang=lang)
    buf = io.StringIO()
    fieldnames = [
        "phone_e164",
        "role",
        "priority_bucket",
        "template_code",
        "is_cng_ev_bus",
        "veh_key",
        "chassis_no",
        "reg_no",
        "customer_name",
        "model",
        "days_25km_1y",
        "est_ticket_inr",
        "message_text",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _fmt_inr(val: float | None) -> str:
    """Format INR in concise Lakhs / Crores / Rupees for executive WhatsApp brief."""
    v = float(val or 0.0)
    if v >= 1e7:
        return f"Rs.{v / 1e7:.2f} Cr"
    if v >= 1e5:
        return f"Rs.{v / 1e5:.2f} L"
    return f"Rs.{v:,.0f}"


def generate_daily_authority_report(
    conn: sqlite3.Connection,
    report_date: str | None = None,
    mode: str = "compact",
    recipient_phone: str | None = None,
    campaign_id: int | None = None,
) -> dict[str, Any]:
    """Generate daily higher-authority WhatsApp briefing from live database state."""
    rdate = report_date or get_ist_today()
    month_prefix = rdate[:7]
    camp_name = None
    if campaign_id is not None:
        crow = conn.execute("SELECT name FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        camp_name = crow["name"] if crow else None

    # Workshop pulse from Gate Register & Item Report / Ageing
    mtd_t0 = conn.execute(
        "SELECT COUNT(*) FROM visits WHERE substr(t0_dt, 1, 7) = ?",
        (month_prefix,),
    ).fetchone()[0]
    mtd_billed = conn.execute(
        "SELECT COUNT(*) FROM visits WHERE substr(visit_dt, 1, 7) = ? AND jc_no IS NOT NULL AND jc_no != ''",
        (month_prefix,),
    ).fetchone()[0]
    mtd_walkaways = conn.execute(
        "SELECT COUNT(*) FROM visits WHERE substr(t0_dt, 1, 7) = ? AND is_unbilled_walkaway = 1",
        (month_prefix,),
    ).fetchone()[0]

    mtd_service_rev = conn.execute(
        "SELECT COALESCE(SUM(grand_total), 0) FROM ageing_invoices WHERE plant='6080' AND stream='05' AND substr(invoice_date, 1, 7) = ?",
        (month_prefix,),
    ).fetchone()[0]
    mtd_otc_rev = conn.execute(
        "SELECT COALESCE(SUM(grand_total), 0) FROM ageing_invoices WHERE plant='6080' AND stream='04' AND substr(invoice_date, 1, 7) = ?",
        (month_prefix,),
    ).fetchone()[0]

    # Today's CRE outreach & conversions (campaign-scoped when campaign_id provided)
    if campaign_id is not None:
        today_calls = conn.execute(
            "SELECT COUNT(*) FROM cre_outreach_log WHERE call_date = ? AND campaign_id = ?",
            (rdate, campaign_id),
        ).fetchone()[0]
        today_booked = conn.execute(
            "SELECT COUNT(*) FROM cre_outreach_log WHERE call_date = ? AND outcome = 'Booked' AND campaign_id = ?",
            (rdate, campaign_id),
        ).fetchone()[0]
        conv_row = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(recovered_revenue_inr), 0) AS rev FROM cre_outreach_log WHERE verified_conversion_jc_no IS NOT NULL AND campaign_id = ?",
            (campaign_id,),
        ).fetchone()
    else:
        today_calls = conn.execute(
            "SELECT COUNT(*) FROM cre_outreach_log WHERE call_date = ?",
            (rdate,),
        ).fetchone()[0]
        today_booked = conn.execute(
            "SELECT COUNT(*) FROM cre_outreach_log WHERE call_date = ? AND outcome = 'Booked'",
            (rdate,),
        ).fetchone()[0]
        conv_row = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(recovered_revenue_inr), 0) AS rev FROM cre_outreach_log WHERE verified_conversion_jc_no IS NOT NULL"
        ).fetchone()

    # Priority queues summary
    p_rows = conn.execute(
        """
        SELECT priority_bucket, COUNT(*) AS cnt, COALESCE(SUM(est_ticket_inr), 0) AS est_rev,
               COALESCE(SUM(ltv_6080_inr), 0) AS ltv
        FROM vehicles_master
        WHERE is_vecv_oem = 0 AND is_b2b_quarantined = 0 AND priority_bucket IS NOT NULL
        GROUP BY priority_bucket
        """
    ).fetchall()
    pmap = {r["priority_bucket"]: dict(r) for r in p_rows}

    ghosts_cnt = conn.execute(
        "SELECT COUNT(*) FROM vehicles_master WHERE is_vecv_oem=0 AND is_b2b_quarantined=0 AND is_active_ghost=1"
    ).fetchone()[0]
    defectors_cnt = conn.execute(
        "SELECT COUNT(*) FROM vehicles_master WHERE is_vecv_oem=0 AND is_b2b_quarantined=0 AND is_6081_defector=1"
    ).fetchone()[0]
    leakage_row = conn.execute(
        "SELECT COUNT(*) AS cnt, COALESCE(SUM(otc_parts_6m_inr),0) AS spend FROM vehicles_master WHERE is_vecv_oem=0 AND is_b2b_quarantined=0 AND is_parts_only_leakage=1"
    ).fetchone()
    major_row = conn.execute(
        "SELECT COUNT(*) AS cnt, COALESCE(SUM(major_overhaul_est_inr),0) AS est FROM vehicles_master WHERE is_vecv_oem=0 AND is_b2b_quarantined=0 AND major_overhaul_due=1"
    ).fetchone()
    fs_15d = conn.execute(
        "SELECT COUNT(*) FROM vehicles_master WHERE is_vecv_oem=0 AND is_b2b_quarantined=0 AND next_fs_stage IS NOT NULL AND predicted_next_fs_dt <= date(?, '+15 days')",
        (rdate,),
    ).fetchone()[0]
    pm_15d = conn.execute(
        "SELECT COUNT(*) FROM vehicles_master WHERE is_vecv_oem=0 AND is_b2b_quarantined=0 AND pm_status IN ('PM Due Window', 'Overdue / Slipping')"
    ).fetchone()[0]
    pending_bl = conn.execute(
        "SELECT COUNT(*) FROM phone_blacklist WHERE status = 'suggested'"
    ).fetchone()[0]

    vip_rows = conn.execute(
        """
        SELECT customer_name, reg_no, chassis_no, priority_bucket, est_ticket_inr, ltv_6080_inr
        FROM vehicles_master
        WHERE is_vecv_oem=0 AND is_b2b_quarantined=0 AND priority_bucket IN ('P1','P2','P3') AND owner_phone IS NOT NULL
        ORDER BY priority_rank_score DESC
        LIMIT 3
        """
    ).fetchall()

    p1 = pmap.get("P1", {"cnt": 0, "est_rev": 0, "ltv": 0})
    p2 = pmap.get("P2", {"cnt": 0, "est_rev": 0, "ltv": 0})
    p3 = pmap.get("P3", {"cnt": 0, "est_rev": 0, "ltv": 0})
    p4 = pmap.get("P4", {"cnt": 0, "est_rev": 0, "ltv": 0})
    p5 = pmap.get("P5", {"cnt": 0, "est_rev": 0, "ltv": 0})

    lines = [
        f"*{BRAND_EN} (6080)*",
        f"*Daily Management CRM Brief | {rdate}*",
        f"Location: {LOCATION_ANCHOR_EN}",
        "",
        f"*1. Workshop Pulse ({month_prefix} MTD):*",
        f"- Gate T0 Entries: {mtd_t0} | Billed JCs: {mtd_billed} | Unbilled T0: {mtd_walkaways}",
        f"- 6080 Service Billing: {_fmt_inr(mtd_service_rev)} | OTC Spares: {_fmt_inr(mtd_otc_rev)}",
        "",
        f"*2. CRE Outreach & Conversions{f' ({camp_name})' if camp_name else ''}:*",
        f"- Calls Logged ({rdate}): {today_calls} | Bookings: {today_booked}",
        f"- Closed-Loop Verified Conversions (All): {conv_row['cnt']} ({_fmt_inr(conv_row['rev'])})",
        "",
        "*3. Priority Pipeline (Revenue at Risk):*",
        f"- P1 Win-Back: {p1['cnt']} vehs ({ghosts_cnt} Ghosts, {defectors_cnt} 6081 Defectors) | LTV {_fmt_inr(p1['ltv'])}",
        f"- P2 Parts-Only Leakage: {leakage_row['cnt']} trucks ({_fmt_inr(leakage_row['spend'])} 6m OTC)",
        f"- P3 PM & Major Overhaul: {p3['cnt']} vehs ({pm_15d} PM Due/Overdue, {major_row['cnt']} Major {_fmt_inr(major_row['est'])})",
        f"- P4 Next 15d Free Service Due: {fs_15d} vehicles (Total P4 pool: {p4['cnt']})",
        f"- P5 25km Corridor Conquest: {p5['cnt']} vehicles",
    ]

    if mode == "detailed":
        # Add top consumables forecast & VIP accounts
        lines.extend([
            "",
            "*4. Top 3 VIP Accounts for Management Follow-up:*",
        ])
        for idx, vr in enumerate(vip_rows, 1):
            label = vr["reg_no"] or vr["chassis_no"]
            lines.append(
                f"{idx}. {vr['customer_name']} ({label}) [{vr['priority_bucket']}] - Est {_fmt_inr(vr['est_ticket_inr'])} | LTV {_fmt_inr(vr['ltv_6080_inr'])}"
            )
        lines.extend([
            "",
            "*5. Action & Hygiene Items:*",
            f"- Pending Staff Phone Blacklist Reviews: {pending_bl}",
            f"- CRE Desk: {CRE_WHATSAPP_DISPLAY} | 24x7 Helpline: {HELPLINE_DISPLAY}",
        ])
    else:
        lines.extend([
            "",
            f"*Action:* {pending_bl} staff numbers pending blacklist review. CRE Desk: {CRE_WHATSAPP_DISPLAY}",
        ])

    report_text = "\n".join(lines)
    clean_rec = "".join(ch for ch in (recipient_phone or "") if ch.isdigit())
    if len(clean_rec) == 10:
        clean_rec = "91" + clean_rec
    wa_url = f"https://wa.me/{clean_rec}?text={quote(report_text)}" if clean_rec else f"https://wa.me/?text={quote(report_text)}"

    return {
        "report_date": rdate,
        "mode": mode,
        "text": report_text,
        "wa_me_url": wa_url,
        "metrics": {
            "mtd_t0": mtd_t0,
            "mtd_billed": mtd_billed,
            "mtd_walkaways": mtd_walkaways,
            "mtd_service_rev": round(mtd_service_rev, 2),
            "mtd_otc_rev": round(mtd_otc_rev, 2),
            "today_calls": today_calls,
            "today_booked": today_booked,
            "verified_conversions": conv_row["cnt"],
            "verified_revenue": round(conv_row["rev"], 2),
            "p1_count": p1["cnt"],
            "p2_count": p2["cnt"],
            "p3_count": p3["cnt"],
            "p4_count": p4["cnt"],
            "p5_count": p5["cnt"],
            "fs_due_15d": fs_15d,
            "pm_due_count": pm_15d,
            "major_overhaul_count": major_row["cnt"],
        },
    }
