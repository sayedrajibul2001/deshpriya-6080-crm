"""Data hygiene, E.164 phone normalization, VIN decoding, and Union-Find entity resolution."""
from difflib import SequenceMatcher
import math
import re
from typing import Iterable

from backend.config import (
    B2B_GARAGE_PATTERNS,
    LOCAL_MEDINIPUR_RTO_PREFIXES,
    WORKSHOP_LAT,
    WORKSHOP_LON,
)

DUMMY_PHONES = {
    "9999999999",
    "8888888888",
    "7777777777",
    "6666666666",
    "1234567890",
    "9876543210",
    "0123456789",
    "9000000000",
    "9123456789",
}

VIN_YEAR_MAP = {
    "K": 2019,
    "L": 2020,
    "M": 2021,
    "N": 2022,
    "P": 2023,
    "R": 2024,
    "S": 2025,
    "T": 2026,
    "V": 2027,
}


def strip_bom(value: object) -> str:
    """Strip UTF-8 BOM and mojibake BOM (ï»¿) plus surrounding whitespace."""
    if value is None:
        return ""
    s = str(value)
    if s.lower() in ("nan", "none", "nat", "null"):
        return ""
    # Strip both genuine UTF-8 BOM and Windows-1252 mojibake BOM repeatedly
    while True:
        cleaned = s.lstrip("\ufeff").lstrip("ï»¿").strip()
        if cleaned == s:
            break
        s = cleaned
    return s


def clean_upper(value: object) -> str:
    """Clean string, strip BOM, and normalize to uppercase."""
    return strip_bom(value).upper()


def parse_number(value: object, default: float | None = None) -> float | None:
    """Parse float safely from comma-formatted or dirty numeric strings."""
    s = strip_bom(value).replace(",", "").strip()
    if not s:
        return default
    try:
        v = float(s)
        if math.isnan(v) or math.isinf(v):
            return default
        return v
    except ValueError:
        return default


def normalize_phone(raw: object, blacklist: set[str] | None = None) -> str | None:
    """Normalize Indian mobile number to 12-digit E.164 (91XXXXXXXXXX), rejecting dummies."""
    s = strip_bom(raw)
    if not s:
        return None
    # Handle float string artifacts like '9830012345.0'
    if s.endswith(".0"):
        s = s[:-2]
    digits = re.sub(r"\D", "", s)
    if len(digits) == 12 and digits.startswith("91"):
        ten = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        ten = digits[1:]
    elif len(digits) == 10:
        ten = digits
    elif len(digits) > 12 and digits.startswith("91"):
        ten = digits[2:12]
    else:
        return None

    if len(ten) != 10 or ten[0] not in ("6", "7", "8", "9"):
        return None
    if len(set(ten)) <= 2 or ten in DUMMY_PHONES:
        return None
    if ten == ten[0] * 10:
        return None
    # Reject obvious sequential ascending/descending patterns
    if ten in ("6789012345", "9876543210", "6543210987"):
        return None

    e164 = "91" + ten
    if blacklist and e164 in blacklist:
        return None
    return e164


def decode_vin_obd(chassis_no: str | None, install_dt: str | None = None) -> tuple[str, int | None]:
    """Decode OBDI vs OBDII from exact install date (override) or VIN 10th character."""
    if install_dt and len(install_dt) >= 10:
        try:
            year = int(install_dt[:4])
            month = int(install_dt[5:7])
            # BSVI OBDII norm rolled out Apr 2023
            if year > 2023 or (year == 2023 and month >= 4):
                return "OBDII", year
            return "OBDI", year
        except ValueError:
            pass

    ch = clean_upper(chassis_no)
    if len(ch) >= 10:
        c10 = ch[9]
        if c10 in VIN_YEAR_MAP:
            yr = VIN_YEAR_MAP[c10]
            return ("OBDII" if yr >= 2023 else "OBDI"), yr
    return "OBDI", None


def is_cng_ev_bus(model: str | None, segment: str | None, fuel: str | None) -> bool:
    """Strict CNG, EV, and Bus detector for T8 routing and zero-AdBlue compliance."""
    m = clean_upper(model)
    seg = clean_upper(segment)
    fl = clean_upper(fuel)
    if "CNG" in fl or "CNG" in m:
        return True
    if "EV" in fl or "ELEC" in fl or bool(re.search(r"\bEV\b|PRO\s*E\b|3012\s*E\b", m)):
        return True
    if seg == "BUS" or any(tok in m for tok in ("BUS", "SKYLINE", "STARLINE", "SCHOOL", "STAFF")):
        return True
    return False


def is_local_medinipur_rto(reg_no: str | None) -> bool:
    """Return True if registration plate belongs to local Purba/Paschim Medinipur / Jhargram RTOs."""
    r = re.sub(r"[^A-Z0-9]", "", clean_upper(reg_no))
    return any(r.startswith(pfx) for pfx in LOCAL_MEDINIPUR_RTO_PREFIXES)


def is_b2b_garage_name(name: str | None) -> bool:
    """Detect B2B reseller/garage accounts that must be quarantined from retail outreach."""
    u = clean_upper(name)
    return any(pat in u for pat in B2B_GARAGE_PATTERNS)


def haversine_km(lat: float | None, lon: float | None) -> float | None:
    """Haversine distance in km from Deshpriya 6080 Talivata workshop."""
    if lat is None or lon is None:
        return None
    try:
        lat1, lon1 = math.radians(WORKSHOP_LAT), math.radians(WORKSHOP_LON)
        lat2, lon2 = math.radians(float(lat)), math.radians(float(lon))
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        return round(6371.0 * 2 * math.asin(math.sqrt(a)), 2)
    except (ValueError, TypeError):
        return None


def normalize_customer_name(raw: object) -> str:
    """Canonicalize SAP/Telematics customer names against truncation & punctuation noise."""
    s = clean_upper(raw)
    if not s:
        return ""
    # Strip M/S prefixes
    s = re.sub(r"^(M\s*/\s*S\.?|MESSRS\.?|MR\.?|SHRI|SMT\.?)\s+", "", s)
    # Remove punctuation
    s = re.sub(r"[.,/&'\"()\-_]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    # Normalize truncated legal suffixes at the end
    s = re.sub(r"\b(PVT\.?|PRIVATE)\s+(LIMITE?D?|LT?D?|L)\s*$", "PVT LTD", s)
    s = re.sub(r"\b(LIMITE?D?|LT?D?|L)\s*$", "LTD", s)
    s = re.sub(r"\bPRIVATE\b", "PVT", s)
    # Common typo normalizations seen in data
    s = s.replace("KALI CHARAN", "KALICHARAN")
    s = s.replace("LOGISTICS", "LOGISTIC")
    s = re.sub(r"\s+", " ", s).strip()
    return s


class UnionFind:
    """Disjoint-set structure for deterministic fleet entity resolution."""

    def __init__(self, items: Iterable[str]):
        self.parent: dict[str, str] = {x: x for x in items}
        self.rank: dict[str, int] = {x: 0 for x in items}

    def find(self, x: str) -> str:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1


def name_similarity(a: str, b: str) -> float:
    """Compute similarity accounting for SAP right-truncation and token reordering."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    # SAP often truncates around 30-35 chars: check prefix equivalence if length >= 18
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if len(shorter) >= 18 and longer.startswith(shorter[:18]):
        # Verify the overlapping prefix matches closely
        overlap = SequenceMatcher(None, shorter, longer[: len(shorter)]).ratio()
        if overlap >= 0.90:
            return 0.95
    seq = SequenceMatcher(None, a, b).ratio()
    ta = set(a.split())
    tb = set(b.split())
    jacc = len(ta & tb) / max(1, len(ta | tb))
    return max(seq, 0.5 * seq + 0.5 * jacc)
