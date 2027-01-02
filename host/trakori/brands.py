"""Brand names the Field Tool can show without the copier parsers."""
from __future__ import annotations

from typing import Any

FAMILIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("toshiba", ("toshiba", "e-studio", "estudio")),
    ("ricoh", ("ricoh", "savin", "lanier", "aficio", "gestetner", "nashuatec", "rex-rotary", "rex rotary", "infotec")),
    ("canon", ("canon", "imagerunner", "imagepress")),
    ("kyocera", ("kyocera", "ecosys", "taskalfa", "copystar", "utax", "triumph-adler", "triumph adler")),
    ("xerox", ("xerox", "altalink", "versalink", "fujifilm", "fuji xerox", "fuji-xerox", "apeos")),
    ("konica", ("konica", "minolta", "bizhub")),
    ("hp", ("hp ", "hp,", "hewlett", "laserjet", "hp laser", "color laserjet")),
    ("brother", ("brother",)),
    ("sharp", ("sharp", "mx-")),
)

LABELS = {
    "toshiba": "Toshiba",
    "ricoh": "Ricoh",
    "canon": "Canon",
    "kyocera": "Kyocera",
    "xerox": "Xerox",
    "konica": "Konica Minolta",
    "hp": "HP",
    "brother": "Brother",
    "sharp": "Sharp",
}

# Certificate Auto Verification choices shown on the Field Tool. The write itself stays on the server.
KYO_CERTIFICATES: tuple[tuple[str, str], ...] = (
    ("0", "No verification"),
    ("1", "Validity period"),
    ("3", "Validity period and server identity"),
    ("5", "Validity period and chain"),
    ("13", "Validity period, chain, and revocation"),
    ("15", "Validity period, server identity, chain, and revocation"),
)


def family(printer: dict[str, Any]) -> str:
    text = f" {printer.get('brand') or ''} {printer.get('model') or ''} ".lower()
    for name, tokens in FAMILIES:
        if any(token in text for token in tokens):
            return name
    return "other"


def label(printer: dict[str, Any]) -> str:
    kind = family(printer)
    if kind in LABELS:
        return LABELS[kind]
    brand = str(printer.get("brand") or "").strip()
    if brand and brand.lower() != "universal":
        return brand
    return "copier"


def kyocera_certificates() -> list[dict[str, str]]:
    return [{"id": code, "name": name} for code, name in KYO_CERTIFICATES]
