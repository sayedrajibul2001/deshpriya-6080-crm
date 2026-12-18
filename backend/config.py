"""Hard business constants, workshop contacts, and guardrail rules for Dealer 6080."""
from pathlib import Path
import re

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "deshpriya_crm.db"
EXPORTS_DIR = DATA_DIR / "exports"
UPLOADS_DIR = DATA_DIR / "uploads"

# Workshop Identity & Contacts
DEALER_CODE = "6080"
COMPETITOR_CODES = {"6081", "6100"}
COMPETITOR_LABELS = {
    "6081": "6081 (Contai)",
    "6100": "6100 (Barasat / Deshpriya Motors)",
}

BRAND_EN = "Eicher Trucks & Buses Service - Deshpriya Engineering"
BRAND_BN = "আইশার ট্রাকস অ্যান্ড বাসেস সার্ভিস - দেশপ্রিয়া ইঞ্জিনিয়ারিং"
BRAND_HI = "आयशर ट्रक्स एंड बसेस सर्विस - देशप्रिया इंजीनियरिंग"

LOCATION_ANCHOR_EN = "NH-116 Highway, Talivata, Nandakumar"
LOCATION_ANCHOR_BN = "NH-116 হাইওয়ে, তালিবাতা, নন্দকুমার"
LOCATION_ANCHOR_HI = "NH-116 हाईवे, तालिवाता, नंदकुमार"

WORKSHOP_LAT = 22.1781784
WORKSHOP_LON = 87.9328510
GOOGLE_MAPS_URL = f"https://maps.google.com/?q={WORKSHOP_LAT},{WORKSHOP_LON}"

CRE_WHATSAPP = "918170039909"
CRE_WHATSAPP_DISPLAY = "+91 81700 39909"
HELPLINE = "918170039914"
HELPLINE_DISPLAY = "+91 81700 39914"

OFFER_TEXT_EN = "Free Checkup + 5% off Parts & 10% off Labor on servicing"
OFFER_TEXT_BN = "ফ্রি চেকআপ + সার্ভিসিংয়ে পার্টসে ৫% এবং লেবারে ১০% ছাড়"
OFFER_TEXT_HI = "फ्री चेकअप + सर्विसिंग पर पार्ट्स में 5% और लेबर में 10% छूट"

# Snapshot & Operational Thresholds
SNAPSHOT_DATE = "2026-12-18"
IST_OUTREACH_START_HOUR = 9
IST_OUTREACH_END_HOUR = 20

# Management-review suggested workshop staff phones (never auto-blacklisted until confirmed, or toggled in-app)
SUGGESTED_STAFF_PHONES = [
    ("918116373742", "High-frequency repeated number in workshop exports (verify staff)"),
    ("919330166967", "High-frequency repeated number in workshop exports (verify staff)"),
    ("919734815205", "High-frequency repeated number in workshop exports (verify staff)"),
]

# Quarantine & Exclusion Patterns
VECV_OEM_CUSTOMER_EXACT = "VE COMMERCIAL VEHICLE LTD"
B2B_GARAGE_PATTERNS = ("KAPOOR DIESEL", "FUTURE AUTOMOBILE", "SHREE MOTORS")
LOCAL_MEDINIPUR_RTO_PREFIXES = ("WB29", "WB31", "WB33")

# Copywriting Guardrails
FORBIDDEN_COPY_SUBSTRINGS = (
    "old interior",
    "90-minute",
    "90 minute",
    "90 min",
    "wheel alignment",
    "maha silverline",
    "silverline",
    "tc-4010",
    "পিন",
    "पिन",
)
FORBIDDEN_PIN_REGEX = re.compile(r"\bpin\b", re.IGNORECASE)
ADBLUE_DEF_REGEX = re.compile(r"\b(adblue|ad-blue|def)\b|অ্যাডব্লু|एडब्लू", re.IGNORECASE)

# Gate Register columns dropped at ingestion (18 dead/redundant columns + duplicate T5-T0)
GATE_REGISTER_DROP_COLS = {
    "Tool Kit",
    "Rope",
    "Spare Wheel",
    "Stereo",
    "Jack & Handle",
    "Wheel Spanner",
    "Tarpaulin",
    "Courtesy & Friendlin",
    "Waiting time for att",
    "Time taken for servi",
    "Cleanliness of the v",
    "Cleanliness & conven",
    "Vehicle Photo",
    "Odometer Reading Pho",
    "Voice recording",
    "Customer Image",
    "T5-T0.1",
}

# Segment median km/day fallbacks (Section 5.2)
SEGMENT_MEDIAN_KM_DAY = {
    "BUS": 208.0,
    "HD": 136.0,
    "LMD": 118.0,
}

DEFAULT_CRES = ["Sefali", "Mukesh", "Dinesh", "Biswajit", "Milan", "Rajibul"]
