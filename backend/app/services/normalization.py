"""Deterministic cleaning, validation and de-duplication keys."""
import re
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import urlparse

EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
DOMAIN_RE = re.compile(r"^(?=.{3,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$")

LEGAL_SUFFIXES = {
    "inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "co", "company",
    "gmbh", "pvt", "private", "plc", "sa", "srl", "bv", "ag", "pty", "group", "holdings",
}


def clean_text(value: object) -> str:
    if value is None:
        return ""
    text = str(value).replace("\x00", " ")
    return re.sub(r"\s+", " ", text).strip()


def clean_email(value: object) -> str | None:
    email = clean_text(value).lower()
    return email or None


def is_valid_email(value: str | None) -> bool:
    return bool(value) and bool(EMAIL_RE.match(value)) and len(value) <= 320


def normalize_company_name(name: str) -> str:
    text = unicodedata.normalize("NFKD", clean_text(name)).encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"&", " and ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    tokens = [t for t in text.split(" ") if t]
    while len(tokens) > 1 and tokens[-1] in LEGAL_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def normalize_person_name(name: str) -> str:
    text = unicodedata.normalize("NFKD", clean_text(name)).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def extract_domain(website: object) -> str | None:
    raw = clean_text(website).lower()
    if not raw:
        return None
    if " " in raw:
        return None
    candidate = raw if "://" in raw else f"https://{raw}"
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    if not DOMAIN_RE.match(host):
        return None
    return host


def normalize_website(website: object, domain: str | None) -> str | None:
    if domain:
        return f"https://{domain}"
    raw = clean_text(website)
    if not raw:
        return None
    return raw if "://" in raw else f"https://{raw}"


def company_dedupe_key(name: str, domain: str | None, country: str | None) -> str:
    if domain:
        return f"domain:{domain}"
    return f"name:{normalize_company_name(name)}|{clean_text(country).lower()}"


def lead_dedupe_key(contact_name: str, contact_email: str | None, company_name: str) -> str:
    if is_valid_email(contact_email):
        return f"email:{contact_email}"
    return f"name:{normalize_person_name(contact_name)}|{normalize_company_name(company_name)}"


def name_similarity(a: str, b: str) -> float:
    na, nb = normalize_company_name(a), normalize_company_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def split_name(full_name: str) -> tuple[str, str]:
    """Return (first_name, full_name) with a safe fallback when the name is empty."""
    cleaned = clean_text(full_name)
    if not cleaned:
        return "there", "there"
    parts = cleaned.split(" ")
    first = parts[0]
    if "@" in first:
        first = first.split("@")[0]
    return first[:60], cleaned
