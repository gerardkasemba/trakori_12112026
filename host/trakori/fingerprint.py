"""Map a copier's SNMP identity to a brand, model, and Windows driver package."""
from __future__ import annotations

import re
import time
from typing import Any

# brand token, display brand, Windows driver name TraKoRi attaches to the queue
SIGNATURES: list[tuple[str, str, str]] = [
    ("ricoh", "Ricoh", "Ricoh Universal PCL6 Driver"),
    ("savin", "Ricoh", "Ricoh Universal PCL6 Driver"),
    ("lanier", "Ricoh", "Ricoh Universal PCL6 Driver"),
    ("aficio", "Ricoh", "Ricoh Universal PCL6 Driver"),
    ("gestetner", "Ricoh", "Ricoh Universal PCL6 Driver"),
    ("nashuatec", "Ricoh", "Ricoh Universal PCL6 Driver"),
    ("rex-rotary", "Ricoh", "Ricoh Universal PCL6 Driver"),
    ("rex rotary", "Ricoh", "Ricoh Universal PCL6 Driver"),
    ("infotec", "Ricoh", "Ricoh Universal PCL6 Driver"),
    ("canon", "Canon", "Canon UFR II / PCL6 Driver"),
    ("imagerunner", "Canon", "Canon UFR II / PCL6 Driver"),
    ("imagepress", "Canon", "Canon UFR II / PCL6 Driver"),
    ("imageclass", "Canon", "Canon UFR II / PCL6 Driver"),
    ("ir-adv", "Canon", "Canon UFR II / PCL6 Driver"),
    ("ir adv", "Canon", "Canon UFR II / PCL6 Driver"),
    ("imageforce", "Canon", "Canon UFR II / PCL6 Driver"),
    ("kyocera", "Kyocera", "Kyocera KX Print Driver"),
    ("ecosys", "Kyocera", "Kyocera KX Print Driver"),
    ("taskalfa", "Kyocera", "Kyocera KX Print Driver"),
    ("copystar", "Kyocera", "Kyocera KX Print Driver"),
    ("utax", "Kyocera", "Kyocera KX Print Driver"),
    ("triumph-adler", "Kyocera", "Kyocera KX Print Driver"),
    ("triumph adler", "Kyocera", "Kyocera KX Print Driver"),
    ("xerox", "Xerox", "Xerox Global Print Driver PCL6"),
    ("altalink", "Xerox", "Xerox Global Print Driver PCL6"),
    ("versalink", "Xerox", "Xerox Global Print Driver PCL6"),
    ("fujifilm", "Xerox", "Xerox Global Print Driver PCL6"),
    ("fuji xerox", "Xerox", "Xerox Global Print Driver PCL6"),
    ("fuji-xerox", "Xerox", "Xerox Global Print Driver PCL6"),
    ("apeos", "Xerox", "Xerox Global Print Driver PCL6"),
    ("konica", "Konica Minolta", "Konica Minolta bizhub Universal"),
    ("minolta", "Konica Minolta", "Konica Minolta bizhub Universal"),
    ("bizhub", "Konica Minolta", "Konica Minolta bizhub Universal"),
    ("toshiba", "Toshiba", "Toshiba Universal Printer Driver"),
    ("e-studio", "Toshiba", "Toshiba Universal Printer Driver"),
    ("hp", "HP", "Windows V4 Universal Driver"),
    ("hewlett", "HP", "Windows V4 Universal Driver"),
    ("laserjet", "HP", "Windows V4 Universal Driver"),
]

FINISHER_TYPES = {
    3: "Stapler",
    4: "Stapler",
    5: "Stapler",
    6: "Booklet Finisher",
    8: "Hole Punch",
    9: "Folder",
    13: "Stacker",
}


def profile(text: str) -> dict[str, str]:
    """Brand and driver for a sysDescr / hrDeviceDescr string."""
    low = (text or "").lower()
    brand, driver = "Universal", "Windows V4 Universal Driver"
    for token, name, package in SIGNATURES:
        if token in low:
            brand, driver = name, package
            break
    model = _model(text, brand)
    return {"brand": brand, "model": model, "driver_name": driver}


def driver_download(brand: str, model: str) -> dict[str, str]:
    """The manufacturer's page for this copier's Windows driver."""
    text = f"{brand} {model}".lower()
    page = _driver_page(text, model)
    if not page:
        return {"url": "", "label": ""}
    url, name = page
    short = _short_model(model)
    label = f"Download the {name}"
    if short:
        label = f"{label} for {short}"
    return {"url": url, "label": label}


def _mentions(text: str, token: str) -> bool:
    if len(token) <= 3:
        return re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", text) is not None
    return token in text


def _driver_page(text: str, model: str) -> tuple[str, str] | None:
    """Official download for the driver this copier uses. Empty when the brand is unknown."""
    if _mentions(text, "brother"):
        code = re.sub(r"[^a-z0-9]", "", re.sub(r"\b(brother|series|printer|printers)\b", " ", model.lower()))
        if len(code) >= 4:
            return (
                "https://support.brother.com/g/b/downloadtop.aspx?c=us&lang=en&prod=" + code + "_us_eu_as",
                "Brother driver",
            )
        return ("https://support.brother.com/g/b/productsearch.aspx?c=us&lang=en&content=dl", "Brother driver")
    if _mentions(text, "lexmark"):
        return ("https://support.lexmark.com/en_us/drivers-downloads.html", "Lexmark driver")
    if any(_mentions(text, token) for token in ("xerox", "altalink", "versalink", "workcentre", "fujifilm", "fuji xerox", "fuji-xerox", "apeos")):
        return ("https://www.support.xerox.com/en-us/product/global-printer-driver/downloads", "Xerox Global Print Driver")
    if any(_mentions(text, token) for token in ("ricoh", "savin", "lanier", "aficio", "gestetner", "nashuatec", "rex-rotary", "rex rotary", "infotec")):
        return ("https://www.ricoh-usa.com/en/support-and-download", "Ricoh PCL6 driver")
    if any(_mentions(text, token) for token in ("canon", "imagerunner", "imagepress", "imageclass", "ir-adv", "ir adv", "imageforce")):
        return ("https://www.usa.canon.com/support/software-and-drivers", "Canon UFR II driver")
    if any(_mentions(text, token) for token in ("kyocera", "ecosys", "taskalfa", "copystar", "utax", "triumph-adler", "triumph adler")):
        return ("https://www.kyoceradocumentsolutions.us/en/support/downloads.html", "Kyocera KX driver")
    if any(_mentions(text, token) for token in ("konica", "minolta", "bizhub")):
        return ("https://www.konicaminolta.com/us-en/support", "Konica Minolta driver")
    if any(_mentions(text, token) for token in ("toshiba", "e-studio", "estudio")):
        return ("https://business.toshiba.com/support-drivers", "Toshiba universal driver")
    if _mentions(text, "sharp") or re.search(r"(?<![a-z0-9])mx-\d", text):
        return ("https://business.sharpusa.com/product-downloads", "Sharp driver")
    if any(_mentions(text, token) for token in ("hp", "hewlett", "laserjet")):
        return ("https://support.hp.com/us-en/drivers/printers", "HP driver")
    return None


def _short_model(model: str) -> str:
    text = re.sub(r"\s+", " ", (model or "").strip())
    text = re.sub(r"\b(series|printer|printers)\b", "", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip(" -")
    for brand in ("lexmark", "brother", "xerox", "ricoh", "canon", "kyocera", "konica minolta",
                  "konica", "minolta", "toshiba", "sharp", "hp", "hewlett-packard", "universal"):
        if text.lower().startswith(brand + " "):
            text = text[len(brand):].strip()
            break
    if text.lower() in {"", "copier", "printer", "universal"}:
        return ""
    return text[:80]


def _model(text: str, brand: str) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return "Copier"
    # Drop a leading brand word so the model is "IM C7010", not "RICOH IM C7010".
    parts = cleaned.split(" ")
    if parts and parts[0].lower() in {brand.lower(), "ricoh", "canon", "kyocera", "xerox", "hp", "toshiba"}:
        parts = parts[1:]
    if not parts:
        return "Copier"
    model = " ".join(parts)[:80]
    return model or cleaned[:80]


# MAC prefixes seen on office copiers. Used only when the copier does not say its own name.
_MAC_BRAND = {
    "00:00:85": "Canon",
    "00:1e:8f": "Canon",
    "2c:9e:fc": "Canon",
    "74:38:b7": "Canon",
    "74:bf:c0": "Canon",
    "84:ba:3b": "Canon",
    "dc:c2:c9": "Canon",
}
_PLACEHOLDER = {"", "unknown", "unknown printer", "printer", "copier", "n/a", "none"}


def brand_from_mac(mac: str) -> str:
    """The maker of this network card, when the address prefix is a known copier brand."""
    parts = (mac or "").lower().replace("-", ":").split(":")
    if len(parts) < 3:
        return ""
    return _MAC_BRAND.get(":".join(parts[:3]), "")


def identify(text: str, mac: str = "") -> dict[str, str]:
    """Brand and driver from the name the copier gave, then from its MAC address."""
    info = profile(text)
    if info["brand"] != "Universal":
        return info
    maker = brand_from_mac(mac)
    if not maker:
        return info
    named = profile(f"{maker} {text or ''}".strip())
    model = named["model"].strip().lower()
    if (text or "").strip().lower() in _PLACEHOLDER or model in _PLACEHOLDER:
        named["model"] = "Copier"
    return named


def supplies_from_snmp(raw: dict[str, Any]) -> dict[str, int]:
    """Turn Printer-MIB marker names and levels into the API's toner map."""
    out: dict[str, int] = {}
    for index in range(1, 8):
        name = str(raw.get(f"name.{index}") or "")
        level = raw.get(f"level.{index}")
        capacity = raw.get(f"capacity.{index}")
        if not isinstance(level, int) or level < 0:
            continue
        percent = level
        if isinstance(capacity, int) and capacity > 0 and level <= capacity:
            percent = int(round(100 * level / capacity))
        key = _toner_key(name)
        if key:
            out[key] = max(0, min(100, percent))
    return out


_COLORS = (
    ("black", "black"),
    ("cyan", "cyan"),
    ("magenta", "magenta"),
    ("yellow", "yellow"),
)
_SHORT = {"bk": "black", "k": "black", "c": "cyan", "m": "magenta", "y": "yellow"}
_SUPPLY_LOOK = {
    "black_toner": ("Black", "#1c1c1c"),
    "cyan_toner": ("Cyan", "#12b5c9"),
    "magenta_toner": ("Magenta", "#d63384"),
    "yellow_toner": ("Yellow", "#e6b325"),
    "belt_unit": ("Belt unit", "#6b7280"),
    "waste_toner": ("Waste toner box", "#8a6a4f"),
    "fuser": ("Fuser", "#6b7280"),
}


def _toner_key(name: str) -> str:
    token = re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()
    if token in _SHORT:
        return _SHORT[token] + "_toner"
    color = next((key for word, key in _COLORS if word in token.split() or word in token), "")
    cartridge = re.search(r"\b(?:tk|ck)\s*\d+([cmyk])\b", token)
    if cartridge:
        return {"c": "cyan", "m": "magenta", "y": "yellow", "k": "black"}[cartridge.group(1)] + "_toner"
    if "waste" in token:
        return "waste_toner"
    if "belt" in token:
        return "belt_unit"
    if "fuser" in token:
        return "fuser"
    if "drum" in token or token.endswith(" opc") or " opc " in f" {token} ":
        return f"{color or 'unit'}_drum"
    if color and "toner" in token:
        return color + "_toner"
    if color and token in {color, f"{color} toner", f"{color} toner cartridge"}:
        return color + "_toner"
    if color:
        return color + "_toner"
    if token:
        return re.sub(r"[^a-z0-9]+", "_", token).strip("_")
    return ""


def merge_supplies(items: list[dict[str, Any]]) -> dict[str, int | None]:
    """One entry per supply. A real percentage wins over an unknown reading."""
    out: dict[str, int | None] = {}
    for item in items:
        key = _toner_key(str(item.get("name") or ""))
        if not key:
            continue
        percent = _percent(item.get("level"), item.get("capacity"))
        if key not in out or (out[key] is None and percent is not None):
            out[key] = percent
        elif percent is not None and out[key] is not None:
            out[key] = percent
    return out


def _percent(level: Any, capacity: Any) -> int | None:
    if not isinstance(level, int) or level < 0:
        return None
    if isinstance(capacity, int) and capacity > 0 and level <= capacity:
        return max(0, min(100, int(round(100 * level / capacity))))
    if level <= 100:
        return level
    return None


def present_supplies(raw: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Labeled meters. Short names such as Y and Yellow become one Yellow bar."""
    merged = merge_supplies([
        {"name": _key_as_name(key), "level": value, "capacity": 100}
        for key, value in (raw or {}).items()
        if not str(key).startswith("_")
    ])
    order = [
        "black_toner", "cyan_toner", "magenta_toner", "yellow_toner",
        "black_drum", "cyan_drum", "magenta_drum", "yellow_drum",
        "belt_unit", "waste_toner", "fuser",
    ]
    keys = [key for key in order if key in merged]
    keys += sorted(key for key in merged if key not in keys)
    rows = []
    for key in keys:
        if key.endswith("_drum"):
            base = _SUPPLY_LOOK.get(key.replace("_drum", "_toner"), ("Drum", "#556B2F"))
            label, color = f"{base[0]} drum", base[1]
        else:
            label, color = _SUPPLY_LOOK.get(key, (_label_from_key(key), "#556B2F"))
        percent = merged[key]
        rows.append({
            "label": label,
            "color": color,
            "group": "toner" if key in {"black_toner", "cyan_toner", "magenta_toner", "yellow_toner"} else "unit",
            "percent": percent,
            "state": "empty" if percent == 0 else ("low" if isinstance(percent, int) and percent <= 10 else ""),
        })
    return rows


def _key_as_name(key: str) -> str:
    text = str(key)
    if text.endswith("_toner"):
        return text[: -len("_toner")].replace("_", " ")
    return text.replace("_", " ")


def _label_from_key(key: str) -> str:
    words = key.replace("_", " ").split()
    return " ".join(word.capitalize() for word in words)


def features_from(extra: dict[str, Any], ipp_attrs: dict[str, Any] | None, detected: list[str] | None = None) -> dict[str, Any]:
    """What the copier reported: trays, duplex, color, stapling, punch, finisher, and fax."""
    attrs = ipp_attrs or {}
    finishings = [int(v) for v in (attrs.get("finishings-supported") or []) if isinstance(v, int)]
    sides = [str(v) for v in (attrs.get("sides-supported") or [])]
    staple = any(code in finishings for code in (4, 8, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23))
    punch = 5 in finishings or any(code in range(70, 76) for code in finishings)
    booklet = 8 in finishings or 50 in finishings or 51 in finishings
    duplex = any(side.startswith("two-sided") for side in sides)
    color = bool(attrs.get("color-supported"))
    trays = []
    for index in range(1, 9):
        name = extra.get(f"in_name.{index}")
        if not isinstance(name, str) or not name.strip():
            continue
        kind = extra.get(f"in_type.{index}")
        description = extra.get(f"in_desc.{index}")
        if _manual_feed(name, kind if isinstance(kind, int) else None):
            continue
        capacity = extra.get(f"in_max.{index}")
        trays.append({
            "name": _tray_label(name, description if isinstance(description, str) else ""),
            "capacity": capacity if isinstance(capacity, int) and capacity > 1 else None,
        })
    outputs = []
    for index in range(1, 6):
        name = extra.get(f"out_name.{index}")
        if isinstance(name, str) and name.strip():
            outputs.append(name.replace("-", " ").capitalize())
    finisher = "None"
    for label in detected or []:
        low = label.lower()
        if "booklet" in low:
            finisher, booklet, staple = "Booklet finisher", True, True
        elif "stapler" in low or low == "staple":
            finisher = "Stapler" if finisher == "None" else finisher
            staple = True
        elif "punch" in low:
            punch = True
        elif "folder" in low and finisher == "None":
            finisher = "Folder"
        elif "stacker" in low and finisher == "None":
            finisher = "Stacker"
        elif low.startswith("tray"):
            label_name = label.split("(")[0].strip()
            if _manual_feed(label_name, None):
                continue
            if any(str(item.get("name") or "").lower() == label_name.lower() for item in trays):
                continue
            trays.append({"name": label_name, "capacity": None})
    if booklet and finisher == "None":
        finisher = "Booklet finisher"
    elif staple and finisher == "None":
        finisher = "Stapler"
    fax = _has_fax(attrs, extra)
    return {
        "color": color,
        "duplex": duplex,
        "staple": staple,
        "punch": punch,
        "finisher": finisher,
        "fax": fax,
        "trays": trays,
        "outputs": outputs,
    }


def _manual_feed(name: str, kind: int | None) -> bool:
    """A one-sheet manual source is a feed mode, not a tray the machine installs."""
    if kind == 5:
        return True
    return name.strip().lower().startswith("manual")


def _tray_label(name: str, description: str = "") -> str:
    short = name.strip()
    detail = description.strip()
    chosen = detail if detail and detail.lower() != short.lower() else short
    return _tray_name(chosen)


def _tray_name(name: str) -> str:
    text = re.sub(r"\s+", " ", name.replace("_", " ")).strip()
    match = re.fullmatch(r"tray\s*(\d+)", text, flags=re.I)
    if match:
        return f"Tray {match.group(1)}"
    if text.lower() in {"mp tray", "mp feeder", "mpt"}:
        return "Multipurpose Feeder"
    if text.lower() == "auto":
        return "Auto"
    return text.title()


def _has_fax(attrs: dict[str, Any], extra: dict[str, Any]) -> bool:
    blob = " ".join(str(value).lower() for value in list(attrs.values())[:40])
    if "fax" in blob or re.search(r"wfx\b", blob):
        return True
    for index in range(1, 9):
        text = str(extra.get(f"device.{index}") or extra.get(f"option.{index}") or "").lower()
        if "fax" in text or re.search(r"wfx\b", text):
            return True
    return False


_fax_seen: dict[str, tuple[float, bool]] = {}


def fax_board(ip: str) -> bool:
    """True when the copier answers the IPP fax path. Cached for ten minutes."""
    host = str(ip or "").strip()
    if not host:
        return False
    moment = time.time()
    cached = _fax_seen.get(host)
    if cached and moment - cached[0] < 600:
        return cached[1]
    found = False
    try:
        from printhub import ipp
        for port, tls in ((443, True), (631, False)):
            try:
                ipp.get_printer_attributes(
                    host, port=port, path="ipp/faxout", tls=tls, timeout=1.5, attrs=["printer-state"],
                )
                found = True
                break
            except (OSError, ipp.IPPError):
                continue
    except Exception:
        found = False
    _fax_seen[host] = (moment, found)
    return found


def present_features(features: dict[str, Any] | None, detected: list[str] | None = None) -> dict[str, Any]:
    base = features if isinstance(features, dict) and features else features_from({}, {}, detected)
    trays = base.get("trays") or []
    tray_text = []
    for tray in trays:
        name = str(tray.get("name") or "Tray")
        capacity = tray.get("capacity")
        tray_text.append(f"{name}, {capacity} sheets" if isinstance(capacity, int) and capacity > 1 else name)
    return {
        "staple": "Yes" if base.get("staple") else "No",
        "punch": "Yes" if base.get("punch") else "No",
        "finisher": base.get("finisher") or "None",
        "fax": "Yes" if base.get("fax") else "No",
        "duplex": "Yes" if base.get("duplex") else "No",
        "color": "Color" if base.get("color") else "Black and white",
        "trays": tray_text,
        "outputs": base.get("outputs") or [],
        "known": bool(features) or bool(detected),
    }


def finishers_from_snmp(raw: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for index in range(1, 8):
        kind = raw.get(f"finisher.{index}")
        if isinstance(kind, int) and kind in FINISHER_TYPES:
            label = FINISHER_TYPES[kind]
            if label not in found:
                found.append(label)
        tray = raw.get(f"tray.{index}")
        if isinstance(tray, int) and tray > 0:
            label = f"Tray {index} ({tray})"
            if label not in found:
                found.append(label)
    return found


def share_name(brand: str, model: str) -> str:
    raw = f"TraKoRi-{brand}-{model}"
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-")
    return cleaned[:80] or "TraKoRi-Printer"


def clean_share_name(text: str) -> str:
    """A Windows printer share name. The words are the person's, not the copier model."""
    name = " ".join((text or "").split())
    if not name:
        raise ValueError("Type a share name.")
    if any(ch in name for ch in '\\/:*?"<>|') or any(ord(ch) < 32 for ch in name):
        raise ValueError('A share name cannot include \\ / : * ? " < > |')
    if name.endswith("."):
        raise ValueError("A share name cannot end with a period.")
    if len(name) > 80:
        raise ValueError("Use 80 characters or fewer.")
    return name


def printer_id(brand: str, model: str, serial: str) -> str:
    tail = re.sub(r"[^A-Za-z0-9]+", "", serial)[-6:].lower() or "01"
    body = re.sub(r"[^a-z0-9]+", "", f"{brand}{model}".lower())[:24] or "copier"
    return f"prn_{body}_{tail}"
