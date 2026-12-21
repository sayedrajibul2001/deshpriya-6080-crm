"""WhatsApp template compliance engine, Owner/Driver CSV exports, and Daily Authority Report."""
import csv
import io
import json
import re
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


OFFERS_SETTINGS_KEY = "whatsapp_offers_json"

BENGALI_STATES = {"WB", "TR"}
HINDI_HIGHWAY_STATES = {
    "UP", "BR", "JH", "HR", "RJ", "MP", "CG", "DL", "UK", "HP", "PB", "CH", "JK", "NL", "AR", "OD",
}
ENGLISH_OWNER_STATES = {
    "MH", "GJ", "KA", "TN", "AP", "TS", "TG", "KL", "GA", "PY", "AS", "ML", "MN", "MZ", "SK",
}
CORPORATE_NAME_RE = re.compile(
    r"\b(PVT|PRIVATE|LTD|LIMITED|LLP|LOGISTICS|INFRA|PROJECTS|ENTERPRISES|ENTERPRISE|"
    r"CORPORATION|CORP|INDUSTRIES|CONSTRUCTIONS|CONSTRUCTION|CARGO|CARRIERS|FREIGHT|"
    r"ROADLINES|ROADWAYS|COLD\s+STORAGE|HOSPITAL|SCHOOL|COLLEGE|ACADEMY|TRUST|MUNICIPAL|"
    r"GOVT|FOUNDATION|AGENCY|AGENCIES|TRADERS|TRADING|MOTORS|ENGINEERING|ENGINEERS|"
    r"BUILDERS|DEVELOPERS|SOLUTIONS|SERVICES|CO\.?)\b",
    re.IGNORECASE,
)
BENGALI_NAME_TOKENS = {
    "MAITY", "JANA", "MANNA", "MONDAL", "MANDAL", "DAS", "SAHOO", "SAHU", "BERA",
    "PRADHAN", "PATRA", "GHOSH", "ROY", "BOSE", "SEN", "DEY", "DUTTA", "SARKAR",
    "CHAKRABORTY", "MUKHERJEE", "BANERJEE", "CHATTERJEE", "BHATTACHARYA", "BISWAS",
    "HALDER", "HAZRA", "KARMAKAR", "KOLEY", "KUILA", "MAHATA", "MALLICK", "MALLIK",
    "MIDYA", "NASKAR", "PAIK", "PAL", "PANDA", "PANJA", "PAUL", "SAHA", "SAMANTA",
    "SANTRA", "MATIA", "BARIK", "GIRI", "DOLAI", "GHORAI", "BHOUMIK", "BHAUMIK",
    "SAU", "DINDA", "METYA", "CHANDA", "KAYAL", "ADAK", "DHARA", "MAJHI", "NAYAK",
    "KUNDU", "NANDA", "PARIA", "BARMAN", "MISTRY", "SHIT", "BAG", "MAL", "SK", "SHEIKH",
}
HINDI_NAME_TOKENS = {
    "YADAV", "SINGH", "SHARMA", "VERMA", "GUPTA", "TIWARI", "PANDEY", "MISHRA",
    "CHAUHAN", "PATEL", "JAISWAL", "AGARWAL", "AGRAWAL", "BANSAL", "GOYAL", "THAKUR",
    "CHAUDHARY", "CHOUDHARY", "DUBEY", "SHUKLA", "SRIVASTAVA", "PRASAD", "PASWAN",
    "MAHTO", "ANSARI", "QURESHI", "PATHAK", "DWIVEDI", "SOLANKI", "RATHORE", "MEHTA",
    "SHAH", "JAIN", "RAJAK",
}


def detect_preferred_language(
    vehicle: dict[str, Any] | None,
    role: str = "owners",
) -> tuple[str, str]:
    """Deterministically select EN/BN/HI based on role, corporate fleet signal, RTO state, and surname."""
    v = vehicle or {}
    reg = (v.get("reg_no") or "").strip().upper()
    st = reg[:2] if len(reg) >= 2 and reg[:2].isalpha() else ""
    cust = (v.get("customer_name") or "").strip().upper()
    tokens = set(re.findall(r"[A-Z]+", cust))
    is_local = bool(v.get("is_local_medinipur"))
    is_6080 = bool(v.get("is_6080_vehicle"))

    if role == "drivers":
        if st in BENGALI_STATES or is_local:
            return "bn", f"{st or 'Local'} Driver"
        if st in HINDI_HIGHWAY_STATES:
            return "hi", f"{st} Highway Driver"
        if not st and (tokens & BENGALI_NAME_TOKENS):
            return "bn", "Local WB Driver"
        return "hi", "Highway Driver Hindi"

    # Owners routing: Corporate -> EN, WB/Local -> BN, Hindi highway states -> HI, other states -> EN
    if cust and CORPORATE_NAME_RE.search(cust):
        return "en", "Corporate Fleet"
    if st in BENGALI_STATES or is_local:
        return "bn", f"{st or 'Local'} RTO"
    if st in HINDI_HIGHWAY_STATES:
        return "hi", f"{st} RTO"
    if st in ENGLISH_OWNER_STATES:
        return "en", f"{st} RTO"
    if tokens & BENGALI_NAME_TOKENS:
        return "bn", "Bengali Name"
    if tokens & HINDI_NAME_TOKENS:
        return "hi", "Hindi Name"
    if is_6080:
        return "bn", "6080 Local Default"
    return "en", "Default English"


def _fmt_nice_date(ymd: str | None) -> str:
    if not ymd:
        return ""
    try:
        return datetime.strptime(ymd[:10], "%Y-%m-%d").strftime("%d %b %Y")
    except ValueError:
        return ymd


def get_active_offers(
    conn: sqlite3.Connection | None = None,
    campaign_id: int | None = None,
) -> dict[str, Any]:
    """Load editable WhatsApp offers from app_settings, falling back to config defaults."""
    data = {
        "offer_en": OFFER_TEXT_EN,
        "offer_bn": OFFER_TEXT_BN,
        "offer_hi": OFFER_TEXT_HI,
        "validity_text": "",
        "sender_name": "Sefali",
    }
    campaign_name = None
    camp_end = None

    if conn is not None:
        row = conn.execute(
            "SELECT value FROM app_settings WHERE key = ?",
            (OFFERS_SETTINGS_KEY,),
        ).fetchone()
        if row and row["value"]:
            try:
                saved = json.loads(row["value"])
                if isinstance(saved, dict):
                    for k in ("offer_en", "offer_bn", "offer_hi", "validity_text", "sender_name"):
                        if saved.get(k) is not None and str(saved.get(k)).strip() != "":
                            data[k] = str(saved[k]).strip()
                        elif k == "validity_text" and k in saved:
                            data[k] = str(saved[k]).strip()
            except Exception:
                pass
        if campaign_id is not None:
            crow = conn.execute(
                "SELECT name, end_date FROM campaigns WHERE id = ?",
                (campaign_id,),
            ).fetchone()
            if crow:
                campaign_name = crow["name"]
                camp_end = crow["end_date"]

    effective_validity = data["validity_text"] or (_fmt_nice_date(camp_end) if camp_end else "")
    return {
        **data,
        "effective_validity": effective_validity,
        "campaign_name": campaign_name,
        "defaults": {
            "offer_en": OFFER_TEXT_EN,
            "offer_bn": OFFER_TEXT_BN,
            "offer_hi": OFFER_TEXT_HI,
            "validity_text": "",
            "sender_name": "Sefali",
        },
    }


def save_active_offers(
    conn: sqlite3.Connection,
    payload: dict[str, Any],
    campaign_id: int | None = None,
) -> dict[str, Any]:
    """Validate and persist editable WhatsApp offers in app_settings (and align campaign.offer_note)."""
    clean = {
        "offer_en": (payload.get("offer_en") or "").strip(),
        "offer_bn": (payload.get("offer_bn") or "").strip(),
        "offer_hi": (payload.get("offer_hi") or "").strip(),
        "validity_text": (payload.get("validity_text") or "").strip(),
        "sender_name": (payload.get("sender_name") or "Sefali").strip() or "Sefali",
    }
    if not clean["offer_en"] or not clean["offer_bn"] or not clean["offer_hi"]:
        raise ValueError("Offer text is required in English, Bengali, and Hindi.")

    all_violations: list[str] = []
    for field_name, val in clean.items():
        if not val:
            continue
        ok, viols = validate_whatsapp_copy(val, is_cng_ev_bus=False)
        if not ok:
            all_violations.extend(f"[{field_name}] {v}" for v in viols)
        if ADBLUE_DEF_REGEX.search(val):
            all_violations.append(
                f"[{field_name}] Global offer text cannot mention AdBlue/DEF (must stay safe for CNG/EV/Bus T8)."
            )
    if all_violations:
        raise ValueError(" | ".join(all_violations))

    conn.execute(
        """
        INSERT INTO app_settings(key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (OFFERS_SETTINGS_KEY, json.dumps(clean, ensure_ascii=False)),
    )
    if campaign_id is not None:
        conn.execute(
            "UPDATE campaigns SET offer_note = ? WHERE id = ?",
            (clean["offer_en"], campaign_id),
        )
    return get_active_offers(conn, campaign_id=campaign_id)


def render_template(
    template_code: str,
    lang: str = "en",
    vehicle: dict[str, Any] | None = None,
    offers: dict[str, Any] | None = None,
    role: str = "owners",
) -> dict[str, Any]:
    """Render a high-conversion, zero-reply self-contained WhatsApp message for T1-T8."""
    v = vehicle or {}
    is_ceb = bool(v.get("is_cng_ev_bus"))
    code = "T8" if is_ceb else (template_code or "T1").upper()
    if code not in {f"T{i}" for i in range(1, 9)}:
        code = "T1"

    req_lang = (lang or "en").lower()
    if req_lang == "auto":
        lang, lang_reason = detect_preferred_language(v, role=role)
    else:
        lang = req_lang if req_lang in ("en", "bn", "hi") else "en"
        lang_reason = "Manual"

    off = offers or {}
    offer_en = (off.get("offer_en") or OFFER_TEXT_EN).strip()
    offer_bn = (off.get("offer_bn") or OFFER_TEXT_BN).strip()
    offer_hi = (off.get("offer_hi") or OFFER_TEXT_HI).strip()
    validity = (off.get("effective_validity") or off.get("validity_text") or "").strip()
    sender = (off.get("sender_name") or "Sefali").strip() or "Sefali"

    reg = v.get("reg_no") or v.get("chassis_no") or "your Eicher vehicle"
    model = v.get("model") or "Eicher"
    cust = (v.get("customer_name") or "Sir/Ma'am").strip()
    next_fs = v.get("next_fs_stage") or "Free Service"
    fs_due_dt = _fmt_nice_date(v.get("predicted_next_fs_dt"))
    est_km = int(v.get("projected_odo") or 0)
    km_str = f"{est_km:,} km" if est_km > 0 else "current mileage"
    major_due = bool(v.get("major_overhaul_due"))
    major_items = (v.get("major_overhaul_items") or "").strip()
    wty_days = v.get("warranty_cliff_days")

    if lang == "bn":
        val_line = f"\n• *মেয়াদ:* {validity} পর্যন্ত" if validity else ""
        action_block = (
            f"*বিশেষ সার্ভিস অফার:*\n"
            f"• {offer_bn}{val_line}\n\n"
            f"*ঠিকানা:* {LOCATION_ANCHOR_BN}\n"
            f"*ম্যাপ:* {GOOGLE_MAPS_URL}\n"
            f"*বুকিং:* {CRE_WHATSAPP_DISPLAY} | *২৪×৭ হেল্পলাইন:* {HELPLINE_DISPLAY}\n\n"
            f"_রিপ্লাই দেওয়ার প্রয়োজন নেই — সরাসরি কল করুন বা ড্রাইভারকে ফরওয়ার্ড করে অগ্রাধিকার বে-তে সার্ভিস নিন।_"
        )
        if code == "T2":
            text = (
                f"*{reg} — জেনুইন পার্টস + ওয়ার্কশপ ফিটিং অফার*\n"
                f"নমস্কার {cust}, {BRAND_BN} থেকে {sender} বলছি।\n\n"
                f"আমাদের তালিবাতা কাউন্টার থেকে জেনুইন পার্টস নেওয়ার জন্য ধন্যবাদ। বারবার সমস্যা এড়াতে প্রশিক্ষিত টেকনিশিয়ান দিয়ে আমাদের বে-তে ফিটিং ও পূর্ণ চেকআপ করান।\n\n"
                f"{action_block}"
            )
        elif code == "T3":
            due_part = f" (সম্ভাব্য তারিখ: *{fs_due_dt}*)" if fs_due_dt else ""
            text = (
                f"*{reg} — {next_fs} ফ্রি সার্ভিস রিমাইন্ডার*\n"
                f"নমস্কার {cust}, {BRAND_BN} থেকে {sender} বলছি।\n\n"
                f"আপনার {model}-এর *{next_fs}*{due_part} এখন আসন্ন (~{km_str})। ওয়ারেন্টি সুরক্ষিত রাখতে সময়মতো ফ্রি কুপনটি সম্পন্ন করুন।\n\n"
                f"{action_block}"
            )
        elif code == "T4":
            text = (
                f"*{reg} — NH-116 হাইওয়ে সার্ভিস সুবিধা*\n"
                f"নমস্কার {cust}, {BRAND_BN} থেকে {sender} বলছি।\n\n"
                f"আপনার {model} নিয়মিত NH-116 (তালিবাতা) রুটে চলাচল করে। পরের হল্টে কোনো অপেক্ষা ছাড়াই অগ্রাধিকার বে-তে চেকআপ ও সার্ভিস করান — ম্যাপ ও অফার নিচে দেওয়া হলো।\n\n"
                f"{action_block}"
            )
        elif code == "T5":
            text = (
                f"*{reg} — অগ্রাধিকার বে ও লোকেশন কার্ড*\n"
                f"{BRAND_BN}\n"
                f"ড্রাইভারকে সরাসরি ফরওয়ার্ড করুন:\n\n"
                f"{action_block}"
            )
        elif code == "T6":
            text = (
                f"*{reg} — আপনার অসম্পূর্ণ ভিজিটের জন্য অগ্রাধিকার স্লট*\n"
                f"নমস্কার {cust}, {BRAND_BN} থেকে {sender} বলছি।\n\n"
                f"সম্প্রতি আপনার গাড়ির গেট এন্ট্রিটি অসম্পূর্ণ থেকে যাওয়ায় আমরা আন্তরিকভাবে দুঃখিত। আপনার সুবিধামতো সময়ে আমরা অগ্রাধিকার বে স্লট নিশ্চিত করছি।\n\n"
                f"{action_block}"
            )
        elif code == "T7":
            wty_txt = f"মাত্র *{wty_days} দিন*" if wty_days is not None else "শীঘ্রই"
            text = (
                f"*{reg} — জরুরি OEM ওয়ারেন্টি চেকআপ ({wty_txt} বাকি)*\n"
                f"নমস্কার {cust}, {BRAND_BN} থেকে {sender} বলছি।\n\n"
                f"আপনার {model}-এর OEM ওয়ারেন্টি মেয়াদ শেষ হওয়ার আগে সম্পূর্ণ ফ্রি চেকআপ করিয়ে নিন, যাতে কোনো যোগ্য কাজ ওয়ারেন্টির আওতায় সম্পন্ন হয়।\n\n"
                f"{action_block}"
            )
        elif code == "T8":
            text = (
                f"*{reg} — CNG/EV/বাস প্রিভেন্টিভ ও সেফটি চেকআপ*\n"
                f"নমস্কার {cust}, {BRAND_BN} থেকে {sender} বলছি।\n\n"
                f"আপনার {model} (~{km_str}) এখন নির্ধারিত মেইনটেন্যান্স ও সেফটি চেকআপের জন্য উপযুক্ত সময়ে রয়েছে। সুরক্ষিত ও নির্বিঘ্ন চলাচলের জন্য আজই স্লট বুক করুন।\n\n"
                f"{action_block}"
            )
        else:  # T1 Paid PM / Major Overhaul / Win-Back
            maj_line = f"\n• নির্ধারিত মেজর কাজ: *{major_items}*" if (major_due and major_items) else ""
            text = (
                f"*{reg} — প্রিভেন্টিভ মেইনটেন্যান্স (PM) অ্যালার্ট*\n"
                f"নমস্কার {cust}, {BRAND_BN} থেকে {sender} বলছি।\n\n"
                f"আপনার {model} (~{km_str}) এখন সার্ভিসিংয়ের উপযুক্ত সময়ে রয়েছে। সময়মতো সার্ভিস করলে ব্রেকডাউন কমে এবং মাইলেজ সুরক্ষিত থাকে।{maj_line}\n\n"
                f"{action_block}"
            )
    elif lang == "hi":
        val_line = f"\n• *वैधता:* {validity} तक" if validity else ""
        action_block = (
            f"*विशेष सर्विस ऑफर:*\n"
            f"• {offer_hi}{val_line}\n\n"
            f"*पता:* {LOCATION_ANCHOR_HI}\n"
            f"*मैप:* {GOOGLE_MAPS_URL}\n"
            f"*बुकिंग:* {CRE_WHATSAPP_DISPLAY} | *24×7 हेल्पलाइन:* {HELPLINE_DISPLAY}\n\n"
            f"_रिप्लाई करने की ज़रूरत नहीं — सीधे कॉल करें या यह मैसेज ड्राइवर को फॉरवर्ड कर प्राथमिकता बे में एंट्री पाएं।_"
        )
        if code == "T2":
            text = (
                f"*{reg} — असली पार्ट्स + वर्कशॉप फिटिंग ऑफर*\n"
                f"नमस्ते {cust}, {BRAND_HI} से {sender} बात कर रही हूँ।\n\n"
                f"हमारे तालिवाता काउंटर से असली ईचर पार्ट्स लेने के लिए धन्यवाद। बार-बार खराबी से बचने के लिए प्रशिक्षित टेक्नीशियन से हमारी बे में फिटिंग और पूरी जांच कराएं।\n\n"
                f"{action_block}"
            )
        elif code == "T3":
            due_part = f" (अनुमानित तिथि: *{fs_due_dt}*)" if fs_due_dt else ""
            text = (
                f"*{reg} — {next_fs} फ्री सर्विस रिमाइंडर*\n"
                f"नमस्ते {cust}, {BRAND_HI} से {sender} बात कर रही हूँ।\n\n"
                f"आपकी {model} की *{next_fs}*{due_part} ड्यू हो रही है (~{km_str})। वारंटी सुरक्षित रखने के लिए समय पर फ्री कूपन पूरा कराएं।\n\n"
                f"{action_block}"
            )
        elif code == "T4":
            text = (
                f"*{reg} — NH-116 हाईवे सर्विस सुविधा*\n"
                f"नमस्ते {cust}, {BRAND_HI} से {sender} बात कर रही हूँ।\n\n"
                f"आपकी {model} नियमित रूप से NH-116 (तालिवाता) रूट पर चलती है। अगले हॉल्ट पर प्राथमिकता बे में चेकअप और सर्विस कराएं — मैप और ऑफर नीचे दिए गए हैं।\n\n"
                f"{action_block}"
            )
        elif code == "T5":
            text = (
                f"*{reg} — प्राथमिकता बे और लोकेशन कार्ड*\n"
                f"{BRAND_HI}\n"
                f"ड्राइवर को सीधे फॉरवर्ड करें:\n\n"
                f"{action_block}"
            )
        elif code == "T6":
            text = (
                f"*{reg} — आपकी पिछली अधूरी विज़िट के लिए प्राथमिकता स्लॉट*\n"
                f"नमस्ते {cust}, {BRAND_HI} से {sender} बात कर रही हूँ।\n\n"
                f"हाल ही में आपकी गाड़ी की गेट एंट्री पूरी नहीं हो सकी, इसके लिए हमें खेद है। हम आपके सुविधाजनक समय पर प्राथमिकता बे स्लॉट आरक्षित कर रहे हैं।\n\n"
                f"{action_block}"
            )
        elif code == "T7":
            wty_txt = f"केवल *{wty_days} दिन*" if wty_days is not None else "जल्द"
            text = (
                f"*{reg} — ज़रूरी OEM वारंटी जांच ({wty_txt} शेष)*\n"
                f"नमस्ते {cust}, {BRAND_HI} से {sender} बात कर रही हूँ।\n\n"
                f"आपकी {model} की OEM वारंटी समाप्त होने से पहले पूरी जांच करा लें, ताकि योग्य कार्य वारंटी में ही कवर हो सकें।\n\n"
                f"{action_block}"
            )
        elif code == "T8":
            text = (
                f"*{reg} — CNG/EV/बस प्रिवेंटिव एवं सेफ्टी जांच*\n"
                f"नमस्ते {cust}, {BRAND_HI} से {sender} बात कर रही हूँ।\n\n"
                f"आपकी {model} (~{km_str}) नियमित मेंटेनेंस और सेफ्टी जांच के लिए ड्यू है। सुरक्षित व निर्बाध संचालन के लिए आज ही स्लॉट बुक करें।\n\n"
                f"{action_block}"
            )
        else:  # T1 Paid PM / Major Overhaul / Win-Back
            maj_line = f"\n• प्रमुख ओवरहॉल कार्य: *{major_items}*" if (major_due and major_items) else ""
            text = (
                f"*{reg} — प्रिवेंटिव मेंटेनेंस (PM) अलर्ट*\n"
                f"नमस्ते {cust}, {BRAND_HI} से {sender} बात कर रही हूँ।\n\n"
                f"आपकी {model} (~{km_str}) सर्विसिंग के सही समय पर है। समय पर PM से ब्रेकडाउन का खतरा कम होता है और माइलेज बेहतर रहता है।{maj_line}\n\n"
                f"{action_block}"
            )
    else:
        val_line = f"\n• *Valid till:* {validity}" if validity else ""
        action_block = (
            f"*Active Workshop Privilege:*\n"
            f"• {offer_en}{val_line}\n\n"
            f"*Location:* {LOCATION_ANCHOR_EN}\n"
            f"*Maps:* {GOOGLE_MAPS_URL}\n"
            f"*Booking:* {CRE_WHATSAPP_DISPLAY} | *24x7 Helpline:* {HELPLINE_DISPLAY}\n\n"
            f"_No need to reply — tap to call {CRE_WHATSAPP_DISPLAY} or forward this message to your driver for direct priority bay entry._"
        )
        if code == "T2":
            text = (
                f"*{reg} — Genuine Parts + Bay Fitting Offer*\n"
                f"Namaskar {cust}, {sender} from {BRAND_EN}.\n\n"
                f"Thank you for buying genuine Eicher spares from our Talivata counter. Protect your uptime by having our trained technicians fit & inspect {reg} inside our workshop bay.\n\n"
                f"{action_block}"
            )
        elif code == "T3":
            due_part = f" (expected *{fs_due_dt}*)" if fs_due_dt else ""
            text = (
                f"*{reg} — {next_fs} Free Service Due*\n"
                f"Namaskar {cust}, {sender} from {BRAND_EN}.\n\n"
                f"Your {model} is approaching *{next_fs}*{due_part} at ~{km_str}. Completing your free coupon on schedule keeps your factory OEM warranty intact.\n\n"
                f"{action_block}"
            )
        elif code == "T4":
            text = (
                f"*{reg} — NH-116 Priority Highway Service*\n"
                f"Namaskar {cust}, {sender} from {BRAND_EN}.\n\n"
                f"Your {model} operates regularly along NH-116 near Talivata. On the next halt, send your truck straight to our priority bay — full offer & highway map are below.\n\n"
                f"{action_block}"
            )
        elif code == "T5":
            text = (
                f"*{reg} — Priority Bay & Maps Card*\n"
                f"{BRAND_EN}\n"
                f"Forward directly to your driver:\n\n"
                f"{action_block}"
            )
        elif code == "T6":
            text = (
                f"*{reg} — Priority Slot for Your Recent Visit*\n"
                f"Namaskar {cust}, {sender} from {BRAND_EN}.\n\n"
                f"We noticed a recent gate entry for {model} ({reg}) could not be completed. We apologize for the inconvenience and have reserved priority bay support at your convenience.\n\n"
                f"{action_block}"
            )
        elif code == "T7":
            wty_txt = f"*{wty_days} days left*" if wty_days is not None else "expiring soon"
            text = (
                f"*{reg} — Urgent OEM Warranty Check ({wty_txt})*\n"
                f"Namaskar {cust}, {sender} from {BRAND_EN}.\n\n"
                f"Your {model} is nearing its OEM warranty expiry. Bring it in for a preventive checkup now so any eligible issues are addressed under warranty before cutoff.\n\n"
                f"{action_block}"
            )
        elif code == "T8":
            text = (
                f"*{reg} — CNG/EV/Bus Safety & PM Checkup*\n"
                f"Namaskar {cust}, {sender} from {BRAND_EN}.\n\n"
                f"Your {model} (~{km_str}) is due for scheduled preventive maintenance and safety inspection. Book a priority bay slot to keep fleet uptime high.\n\n"
                f"{action_block}"
            )
        else:  # T1 Paid PM / Major Overhaul / Win-Back
            maj_line = f"\n• Due overhaul items: *{major_items}*" if (major_due and major_items) else ""
            text = (
                f"*{reg} — Preventive Maintenance (PM) Due*\n"
                f"Namaskar {cust}, {sender} from {BRAND_EN}.\n\n"
                f"Your {model} (~{km_str}) is right in its scheduled PM window. Timely service prevents costly highway breakdowns and protects fuel economy.{maj_line}\n\n"
                f"{action_block}"
            )

    ok, violations = validate_whatsapp_copy(text, is_cng_ev_bus=is_ceb)
    if not ok:
        raise ValueError(f"Guardrail violation in template {code}/{lang}: {violations}")

    phone = v.get("owner_phone") or v.get("driver_phone") or ""
    wa_url = f"https://wa.me/{phone}?text={quote(text)}" if phone else f"https://wa.me/?text={quote(text)}"
    return {
        "template_code": code,
        "lang": lang,
        "lang_reason": lang_reason,
        "is_cng_ev_bus": is_ceb,
        "text": text,
        "wa_me_url": wa_url,
        "compliant": ok,
        "violations": violations,
    }


def build_bulk_whatsapp_queue(
    conn: sqlite3.Connection,
    source: str = "pm_major",
    bucket: str = "ALL",
    focus: str = "pm_major",
    queue_type: str = "owners",
    lang: str = "en",
    limit: int = 50,
    skip_already_sent: bool = True,
    campaign_id: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """Build a deduplicated, guardrail-checked Bulk WhatsApp queue with campaign sent tracking."""
    offers = get_active_offers(conn, campaign_id=campaign_id)
    active_bl = {
        r["phone_e164"]
        for r in conn.execute("SELECT phone_e164 FROM phone_blacklist WHERE status='active'").fetchall()
    }

    sent_vehs: set[str] = set()
    sent_phones: set[str] = set()
    if campaign_id is not None:
        for sr in conn.execute(
            """
            SELECT veh_key, contact_phone FROM cre_outreach_log
            WHERE campaign_id = ? AND outcome IN ('WhatsApp Sent', 'Booked', 'Service Done - 6080')
            """,
            (campaign_id,),
        ).fetchall():
            if sr["veh_key"]:
                sent_vehs.add(sr["veh_key"])
            if sr["contact_phone"]:
                sent_phones.add(sr["contact_phone"])

    # Gather owner phones globally across eligible vehicles so drivers never overlap owners
    owner_phones_seen: set[str] = {
        r["owner_phone"]
        for r in conn.execute(
            """
            SELECT DISTINCT owner_phone FROM vehicles_master
            WHERE is_vecv_oem = 0 AND is_b2b_quarantined = 0
              AND owner_phone IS NOT NULL AND owner_phone != ''
            """
        ).fetchall()
        if r["owner_phone"] not in active_bl
    }

    if source == "campaign_optimizer":
        from backend.analytics import get_campaign_conversion_optimizer
        opt = get_campaign_conversion_optimizer(
            conn,
            start_date=start_date,
            end_date=end_date,
            daily_cap=min(200, max(20, limit)),
            focus=focus,
            include_sundays=True,
            bundle_by_owner=True,
            campaign_id=campaign_id,
        )
        raw_rows = opt["items"]
    elif source == "pm_major":
        raw_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM vehicles_master
                WHERE is_vecv_oem = 0 AND is_b2b_quarantined = 0
                  AND is_6080_vehicle = 1
                  AND next_fs_stage IS NULL
                  AND COALESCE(priority_bucket, '') != 'P4'
                  AND COALESCE(pm_status, '') != 'Dormant (>2yr)'
                  AND (pm_status IN ('PM Due Window', 'Overdue / Slipping') OR major_overhaul_due = 1)
                  AND (last_disposition IS NULL OR last_disposition != 'Vehicle Sold')
                ORDER BY major_overhaul_due DESC, priority_rank_score DESC
                """
            ).fetchall()
        ]
    elif source == "next_fs":
        raw_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM vehicles_master
                WHERE is_vecv_oem = 0 AND is_b2b_quarantined = 0
                  AND next_fs_stage IS NOT NULL AND predicted_next_fs_dt IS NOT NULL
                  AND (last_disposition IS NULL OR last_disposition != 'Vehicle Sold')
                ORDER BY predicted_next_fs_dt ASC, days_25km_1y DESC
                """
            ).fetchall()
        ]
    else:  # bucket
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
        raw_rows = [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM vehicles_master WHERE {' AND '.join(where)} ORDER BY priority_bucket ASC, priority_rank_score DESC",
                params,
            ).fetchall()
        ]

    items: list[dict[str, Any]] = []
    seen_phones: set[str] = set()
    skipped_sent = 0
    lang_breakdown: dict[str, int] = {"en": 0, "bn": 0, "hi": 0}

    for r in raw_rows:
        if queue_type == "owners":
            phone = r.get("owner_phone")
        else:
            phone = r.get("driver_phone")
            if phone and phone in owner_phones_seen:
                continue

        if not phone or phone in active_bl or len(phone) != 12 or not phone.startswith("91"):
            continue
        if phone in seen_phones:
            continue

        already_sent = (r.get("veh_key") in sent_vehs) or (phone in sent_phones)
        if skip_already_sent and already_sent:
            skipped_sent += 1
            continue

        seen_phones.add(phone)
        tpl_code = "T8" if r.get("is_cng_ev_bus") else (r.get("recommended_template") or "T1")
        if source == "pm_major" and not r.get("is_cng_ev_bus"):
            tpl_code = "T1"
        elif source == "next_fs" and not r.get("is_cng_ev_bus"):
            tpl_code = "T3"

        v_copy = {**r, "owner_phone": phone if queue_type == "owners" else None, "driver_phone": phone if queue_type == "drivers" else None}
        rendered = render_template(tpl_code, lang=lang, vehicle=v_copy, offers=offers, role=queue_type)
        r_lang = rendered["lang"]
        lang_breakdown[r_lang] = lang_breakdown.get(r_lang, 0) + 1
        items.append({
            "veh_key": r.get("veh_key"),
            "reg_no": r.get("reg_no") or "",
            "chassis_no": r.get("chassis_no") or "",
            "customer_name": r.get("customer_name") or "",
            "model": r.get("model") or "",
            "priority_bucket": r.get("priority_bucket") or "",
            "phone_e164": phone,
            "role": "OWNER" if queue_type == "owners" else "DRIVER",
            "lang": r_lang,
            "lang_reason": rendered["lang_reason"],
            "template_code": rendered["template_code"],
            "is_cng_ev_bus": int(bool(r.get("is_cng_ev_bus"))),
            "next_fs_stage": r.get("next_fs_stage"),
            "pm_status": r.get("pm_status"),
            "major_overhaul_due": int(bool(r.get("major_overhaul_due"))),
            "est_ticket_inr": round(float(r.get("est_ticket_inr") or 0)),
            "already_sent": already_sent,
            "message_text": rendered["text"],
            "wa_me_url": f"https://wa.me/{phone}?text={quote(rendered['text'])}",
        })
        if len(items) >= limit:
            break

    return {
        "source": source,
        "queue_type": queue_type,
        "lang": lang,
        "lang_breakdown": lang_breakdown,
        "count": len(items),
        "skipped_already_sent": skipped_sent,
        "ist_lock": get_ist_lock_status(),
        "offers": offers,
        "items": items,
    }


def build_whatsapp_export_rows(
    conn: sqlite3.Connection,
    queue_type: str = "owners",
    bucket: str | None = None,
    lang: str = "en",
    campaign_id: int | None = None,
) -> list[dict[str, Any]]:
    """Build Owner or Driver WhatsApp export rows with strict zero-overlap, live offers, and T8 guardrails."""
    offers = get_active_offers(conn, campaign_id=campaign_id)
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
        rendered = render_template(tpl_code, lang=lang, vehicle=r, offers=offers, role=queue_type)
        export_rows.append({
            "phone_e164": phone,
            "role": "OWNER" if queue_type == "owners" else "DRIVER",
            "lang": rendered["lang"],
            "lang_reason": rendered["lang_reason"],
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
    campaign_id: int | None = None,
) -> str:
    """Serialize compliant WhatsApp export queue to CSV string."""
    rows = build_whatsapp_export_rows(conn, queue_type=queue_type, bucket=bucket, lang=lang, campaign_id=campaign_id)
    buf = io.StringIO()
    fieldnames = [
        "phone_e164",
        "role",
        "lang",
        "lang_reason",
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
        today_row = conn.execute(
            """
            SELECT SUM(CASE WHEN outcome != 'WhatsApp Sent' THEN 1 ELSE 0 END) AS attempted,
                   SUM(CASE WHEN outcome NOT IN ('WhatsApp Sent', 'Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS connected,
                   SUM(CASE WHEN outcome IN ('Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS unconnected,
                   SUM(CASE WHEN outcome = 'WhatsApp Sent' THEN 1 ELSE 0 END) AS wa_sent,
                   SUM(CASE WHEN outcome = 'Booked' THEN 1 ELSE 0 END) AS booked,
                   SUM(CASE WHEN outcome = 'Service Done - 6080' THEN 1 ELSE 0 END) AS service_done
            FROM cre_outreach_log WHERE call_date = ? AND campaign_id = ?
            """,
            (rdate, campaign_id),
        ).fetchone()
        conv_row = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(recovered_revenue_inr), 0) AS rev FROM cre_outreach_log WHERE verified_conversion_jc_no IS NOT NULL AND campaign_id = ?",
            (campaign_id,),
        ).fetchone()
    else:
        today_row = conn.execute(
            """
            SELECT SUM(CASE WHEN outcome != 'WhatsApp Sent' THEN 1 ELSE 0 END) AS attempted,
                   SUM(CASE WHEN outcome NOT IN ('WhatsApp Sent', 'Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS connected,
                   SUM(CASE WHEN outcome IN ('Not Reachable', 'Wrong Number') THEN 1 ELSE 0 END) AS unconnected,
                   SUM(CASE WHEN outcome = 'WhatsApp Sent' THEN 1 ELSE 0 END) AS wa_sent,
                   SUM(CASE WHEN outcome = 'Booked' THEN 1 ELSE 0 END) AS booked,
                   SUM(CASE WHEN outcome = 'Service Done - 6080' THEN 1 ELSE 0 END) AS service_done
            FROM cre_outreach_log WHERE call_date = ?
            """,
            (rdate,),
        ).fetchone()
        conv_row = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(recovered_revenue_inr), 0) AS rev FROM cre_outreach_log WHERE verified_conversion_jc_no IS NOT NULL"
        ).fetchone()
    today_attempted = (today_row["attempted"] or 0) if today_row else 0
    today_connected = (today_row["connected"] or 0) if today_row else 0
    today_unconnected = (today_row["unconnected"] or 0) if today_row else 0
    today_wa_sent = (today_row["wa_sent"] or 0) if today_row else 0
    today_booked = (today_row["booked"] or 0) if today_row else 0
    today_service_done = (today_row["service_done"] or 0) if today_row else 0
    today_calls = today_attempted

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
        f"- Actual Connected Calls ({rdate}): {today_connected} | Total Attempts: {today_attempted} ({today_unconnected} unreachable/wrong)",
        f"- Booked: {today_booked} | Service Done (6080): {today_service_done} | WhatsApp Sent: {today_wa_sent}",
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
