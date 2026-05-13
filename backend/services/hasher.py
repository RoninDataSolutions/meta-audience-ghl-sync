import hashlib
import re


def _sha256(value: str) -> str:
    """SHA256 hash a lowercase, trimmed string."""
    return hashlib.sha256(value.lower().strip().encode("utf-8")).hexdigest()


def hash_email(email: str | None) -> str:
    if not email or not email.strip():
        return ""
    return _sha256(email)


def hash_phone(phone: str | None) -> str:
    """
    Meta spec: digits only with country code, NO leading '+', then SHA-256.
    A 10-digit US number gets a leading '1' assumed.
    """
    if not phone or not phone.strip():
        return ""
    digits = re.sub(r"\D", "", phone.strip())
    if len(digits) == 10:
        digits = "1" + digits
    return _sha256(digits) if digits else ""


def hash_name(name: str | None) -> str:
    if not name or not name.strip():
        return ""
    return _sha256(name)


def hash_field(value: str | None) -> str:
    if not value or not value.strip():
        return ""
    return _sha256(value)


def hash_country(country: str | None) -> str:
    """Meta spec: 2-letter ISO code, lowercase, SHA-256. Defaults to 'us'."""
    if not country or not country.strip():
        return _sha256("us")
    c = re.sub(r"[^A-Za-z]", "", country).lower()[:2]
    return _sha256(c or "us")


def prepare_contact_row(contact: dict, normalized_value: int) -> list:
    """Prepare a single contact row for Meta upload.
    Schema: [EMAIL, PHONE, FN, LN, CT, ST, ZIP, COUNTRY, LOOKALIKE_VALUE]
    All PII fields are SHA-256 hashed (Meta requires this).
    LOOKALIKE_VALUE is the LTV percentile (0-100), NOT hashed.
    """
    return [
        hash_email(contact.get("email")),
        hash_phone(contact.get("phone")),
        hash_name(contact.get("firstName")),
        hash_name(contact.get("lastName")),
        hash_field(contact.get("city")),
        hash_field(contact.get("state")),
        hash_field(contact.get("postalCode")),
        hash_country(contact.get("country")),
        normalized_value,
    ]
