"""Windows PrintTicket bridge.

The model never writes driver bytes. It may only name a feature and an option
that this driver already published. prntvpt.dll merges that choice and the
driver itself builds the DEVMODE.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any
from xml.sax.saxutils import escape

from .config import is_windows, simulate

PSF = "http://schemas.microsoft.com/windows/2003/08/printing/printschemaframework"
PSK = "http://schemas.microsoft.com/windows/2003/08/printing/printschemakeywords"
_JOB = 2
_USER_DEFAULT = 0

_FEATURE_LABELS = {
    "PageMediaSize": "Paper size",
    "JobDuplexAllDocumentsContiguously": "Sides",
    "PageOutputColor": "Color",
    "JobOutputColor": "Color",
    "DocumentOutputColor": "Color",
    "JobInputBin": "Paper tray",
    "PageInputBin": "Paper tray",
    "DocumentBinding": "Booklet and binding",
    "JobStaple": "Staple",
    "DocumentStaple": "Staple",
    "JobHolePunch": "Hole punch",
    "JobFold": "Fold",
    "DocumentFold": "Fold",
    "PageMediaType": "Paper type",
    "JobNUpAllDocumentsContiguously": "Pages on each sheet",
}
_OPTION_LABELS = {
    "OneSided": "One side",
    "TwoSidedLongEdge": "Both sides, long edge",
    "TwoSidedShortEdge": "Both sides, short edge",
    "NorthAmericaLetter": "Letter",
    "NorthAmericaLegal": "Legal",
    "NorthAmericaTabloid": "11×17",
    "NorthAmerica11x17": "11×17",
    "ISOA4": "A4",
    "ISOA3": "A3",
    "None": "None",
    "BookletLeftEdge": "Booklet, left edge",
    "BookletRightEdge": "Booklet, right edge",
    "SaddleStitch": "Saddle stitch",
    "AutoSelect": "Let the copier choose",
    "Monochrome": "Black and white",
    "Grayscale": "Black and white",
    "Color": "Color",
}
_PRIMARY = list(_FEATURE_LABELS)
_BLOCKED = {"AdminSettings", "DeviceSettings"}

_FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<psf:PrintCapabilities xmlns:psf="http://schemas.microsoft.com/windows/2003/08/printing/printschemaframework" xmlns:psk="http://schemas.microsoft.com/windows/2003/08/printing/printschemakeywords" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" version="1">
  <psf:Feature name="psk:PageMediaSize">
    <psf:Property name="psk:DisplayName"><psf:Value xsi:type="xsd:string">Paper size</psf:Value></psf:Property>
    <psf:Option name="psk:NorthAmericaLetter"><psf:Property name="psk:DisplayName"><psf:Value xsi:type="xsd:string">Letter</psf:Value></psf:Property></psf:Option>
    <psf:Option name="psk:NorthAmericaLegal"/>
    <psf:Option name="psk:NorthAmerica11x17"/>
    <psf:Option name="psk:ISOA4"/>
  </psf:Feature>
  <psf:Feature name="psk:DocumentBinding">
    <psf:Option name="psk:None"/>
    <psf:Option name="psk:BookletLeftEdge"/>
    <psf:Option name="psk:BookletRightEdge"/>
  </psf:Feature>
  <psf:Feature name="psk:JobStaple">
    <psf:Option name="psk:None"/>
    <psf:Option name="psk:SaddleStitch"/>
    <psf:Option name="psk:TopLeft"/>
  </psf:Feature>
  <psf:Feature name="psk:JobDuplexAllDocumentsContiguously">
    <psf:Option name="psk:OneSided"/>
    <psf:Option name="psk:TwoSidedLongEdge"/>
    <psf:Option name="psk:TwoSidedShortEdge"/>
  </psf:Feature>
  <psf:Feature name="psk:JobInputBin">
    <psf:Option name="psk:AutoSelect"/>
    <psf:Option name="psk:Tray1"/>
    <psf:Option name="psk:BypassTray"/>
    <psf:Option name="psk:Manual" constrained="psk:DeviceSettings"/>
  </psf:Feature>
  <psf:Feature name="psk:PageOutputColor">
    <psf:Option name="psk:Color"/>
    <psf:Option name="psk:Monochrome"/>
  </psf:Feature>
</psf:PrintCapabilities>
"""


class PrintTicketError(Exception):
    pass


def local_name(token: str) -> str:
    text = str(token or "").strip()
    if "}" in text:
        text = text.rsplit("}", 1)[-1]
    if ":" in text:
        text = text.split(":", 1)[1]
    return text


def _label(name: str, supplied: str, table: dict[str, str]) -> str:
    shown = " ".join(str(supplied or "").split())
    if shown and shown != name and not shown.startswith("psk:"):
        return shown
    if name in table:
        return table[name]
    spaced = ""
    for ch in name:
        if ch.isupper() and spaced and not spaced.endswith(" "):
            spaced += " "
        spaced += ch
    return spaced[:1].upper() + spaced[1:] if spaced else name


def _display(node: ET.Element) -> str:
    for prop in list(node):
        if local_name(prop.tag) != "Property":
            continue
        if local_name(prop.attrib.get("name", "")) != "DisplayName":
            continue
        for child in list(prop):
            if local_name(child.tag) == "Value" and (child.text or "").strip():
                return child.text.strip()
    return ""


def parse_capabilities(xml_text: str) -> dict[str, Any]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise PrintTicketError("Windows returned driver settings that could not be read.") from exc
    features = []
    for node in root.iter():
        if local_name(node.tag) != "Feature":
            continue
        qualified = str(node.attrib.get("name") or "")
        name = local_name(qualified)
        if not name:
            continue
        options = []
        for option in list(node):
            if local_name(option.tag) != "Option":
                continue
            constrained = local_name(option.attrib.get("constrained", ""))
            if constrained in _BLOCKED:
                continue
            option_name = local_name(option.attrib.get("name", ""))
            if not option_name:
                continue
            options.append({
                "name": option_name,
                "qualified": str(option.attrib.get("name") or option_name),
                "display_name": _label(option_name, _display(option), _OPTION_LABELS),
            })
        if not options:
            continue
        features.append({
            "name": name,
            "qualified": qualified or name,
            "display_name": _label(name, _display(node), _FEATURE_LABELS),
            "options": options,
        })
    if not features:
        raise PrintTicketError("This driver did not publish any settings TraKoRi can use.")
    namespaces = {"psf": PSF, "psk": PSK, "xsi": "http://www.w3.org/2001/XMLSchema-instance", "xsd": "http://www.w3.org/2001/XMLSchema"}
    namespaces.update(dict(re.findall(r'xmlns:([A-Za-z0-9]+)="([^"]+)"', xml_text)))
    return {"features": features, "namespaces": namespaces}


def _scope_rank(name: str) -> int:
    if name.startswith("Job"):
        return 0
    if name.startswith("Document"):
        return 1
    if name.startswith("Page"):
        return 2
    return 3


def job_level(features: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One dropdown per name. The job-level setting wins over page and document copies."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for feature in features:
        key = str(feature.get("display_name") or feature.get("name") or "").casefold()
        if key not in grouped:
            order.append(key)
            grouped[key] = []
        grouped[key].append(feature)
    kept: list[dict[str, Any]] = []
    for key in order:
        group = grouped[key]
        if len(group) == 1:
            kept.append(group[0])
            continue
        group.sort(key=lambda item: (_scope_rank(str(item.get("name") or "")), str(item.get("name") or "")))
        kept.append(group[0])
    return kept


_GROUPS = (
    ("paper", "Paper", ("MediaSize", "MediaType", "InputBin", "MediaColor", "Letterhead", "EdgeToEdge", "Paper")),
    ("layout", "Layout", ("Duplex", "NUp", "Orientation", "Scaling", "PageOrder", "Poster", "Booklet", "Mirror", "Copies", "CopyCount", "PresentationDirection", "ImageDirection", "Negative", "Border", "PrintFormat", "Overlap", "Crop", "Assembly", "Rotate180", "BothSides", "Font", "Frame", "Layer")),
    ("color", "Color", ("OutputColor", "ColorMode", "Resolution", "Halftone", "Quality", "Toner", "Saturation", "ICM", "ColorManagement", "Eco", "TextAsBlack", "BlackText", "BlackGraphics", "EdgeSmoothing", "ColorAdjustment", "DryTime", "Gloss", "OutputProfile", "EasyColor", "NeutralGray", "InkSpread", "RGB", "Optim", "GraphicsMode")),
    ("finishing", "Finishing", ("Stapl", "HolePunch", "Punch", "Fold", "OutputBin", "Collate", "Bind", "Offset")),
    ("pages", "Pages", ("Cover", "Insert", "Watermark", "Header", "Footer", "Overlay", "Exception", "Chapter", "Transparency")),
    ("job", "Job", ("Storage", "Accounting", "Login", "Authentication", "Notification", "SaveAndPrint", "Suspend", "JobName", "Domain")),
)


def _group_id(name: str) -> str:
    folded = name.casefold()
    for group_id, _label, needles in _GROUPS:
        if any(needle.casefold() in folded for needle in needles):
            return group_id
    return "other"


def present(capability: dict[str, Any]) -> dict[str, Any]:
    """Every setting a person can pick, grouped into the tabs on the job page."""
    features = job_level(list(capability.get("features") or []))
    by_name = {item["name"]: item for item in features}
    primary = [by_name[name] for name in _PRIMARY if name in by_name]
    seen = {item["name"] for item in primary}
    more = [item for item in features if item["name"] not in seen]
    buckets: dict[str, list[dict[str, Any]]] = {group_id: [] for group_id, _label, _needles in _GROUPS}
    buckets["other"] = []
    for item in primary + more:
        buckets[_group_id(str(item.get("name") or ""))].append(item)
    groups = [
        {"id": group_id, "label": label, "features": buckets[group_id]}
        for group_id, label, _needles in _GROUPS
        if buckets[group_id]
    ]
    if buckets["other"]:
        groups.append({"id": "other", "label": "More", "features": buckets["other"]})
    return {"primary": primary, "more": more, "more_hidden": len(more), "groups": groups}


def fixture() -> dict[str, Any]:
    return parse_capabilities(_FIXTURE)


def read_capabilities(queue: str) -> dict[str, Any]:
    if simulate() or not is_windows():
        return fixture()
    xml_text = _windows_capabilities(queue)
    return parse_capabilities(xml_text)


def build_ticket(capability: dict[str, Any], selected: list[dict[str, str]]) -> str:
    by_name = {item["name"]: item for item in capability.get("features") or []}
    namespaces = capability.get("namespaces") or {
        "psf": PSF, "psk": PSK,
        "xsi": "http://www.w3.org/2001/XMLSchema-instance",
        "xsd": "http://www.w3.org/2001/XMLSchema",
    }
    declared = " ".join(f'xmlns:{prefix}="{escape(uri)}"' for prefix, uri in namespaces.items())
    parts = [f'<?xml version="1.0" encoding="UTF-8"?><psf:PrintTicket {declared} version="1">']
    for item in selected:
        feature = by_name.get(item["feature"])
        if feature is None:
            continue
        option = next((row for row in feature["options"] if row["name"] == item["option"]), None)
        if option is None:
            continue
        parts.append(
            f'<psf:Feature name="{escape(feature["qualified"])}">'
            f'<psf:Option name="{escape(option["qualified"])}"/>'
            "</psf:Feature>"
        )
    parts.append("</psf:PrintTicket>")
    return "".join(parts)


def devmode_for(queue: str, capability: dict[str, Any], selected: list[dict[str, str]], base: bytes | None) -> bytes:
    """Ask the driver to build the bytes. Tests use a stand-in with the same private tail."""
    blob, _changes, _kept = apply_choices(queue, capability, selected, base)
    return blob


def apply_choices(queue: str, capability: dict[str, Any], selected: list[dict[str, str]], base: bytes | None) -> tuple[bytes, list[str], list[dict[str, str]]]:
    """Driver bytes, sentences for settings Windows changed, and the settings it kept."""
    if not selected:
        raise PrintTicketError("Choose at least one setting.")
    ticket = build_ticket(capability, selected)
    if "<" not in ticket or "Feature" not in ticket:
        raise PrintTicketError("Those settings could not be prepared.")
    if simulate() or not is_windows():
        return _stand_in(selected, base), [], [dict(item) for item in selected]
    return _windows_convert(queue, capability, selected, ticket, base)


def parse_ticket_choices(xml_text: str) -> dict[str, str]:
    """The one option a print ticket chose for each feature."""
    if not xml_text or "<" not in xml_text:
        return {}
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return {}
    chosen: dict[str, str] = {}
    for node in root.iter():
        if local_name(node.tag) != "Feature":
            continue
        name = local_name(node.attrib.get("name", ""))
        if not name or name in chosen:
            continue
        for option in list(node):
            if local_name(option.tag) != "Option":
                continue
            option_name = local_name(option.attrib.get("name", ""))
            if option_name:
                chosen[name] = option_name
                break
    return chosen


def _feature_by_name(capability: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["name"]: item for item in capability.get("features") or []}


def _option_label(feature: dict[str, Any] | None, option_name: str) -> str:
    if feature:
        for option in feature.get("options") or []:
            if option.get("name") == option_name:
                return str(option.get("display_name") or option_name)
    return _label(option_name, "", _OPTION_LABELS)


def _feature_label(feature: dict[str, Any] | None, name: str) -> str:
    if feature and feature.get("display_name"):
        return str(feature["display_name"])
    return _label(name, "", _FEATURE_LABELS)


def _booklet_reason(feature: str, asked: list[dict[str, str]]) -> str:
    if feature != "PageMediaSize":
        return ""
    booklet_features = {"DocumentBinding", "JobStaple", "DocumentStaple", "JobFold", "DocumentFold"}
    booklet_options = {"SaddleStitch", "BookletLeftEdge", "BookletRightEdge"}
    for item in asked:
        if item.get("feature") in booklet_features or item.get("option") in booklet_options:
            return " so the booklet fits"
        if "Booklet" in str(item.get("option") or ""):
            return " so the booklet fits"
    return ""


def _choice_row(capability: dict[str, Any], feature_name: str, option_name: str, reason: str = "") -> dict[str, str]:
    feature = _feature_by_name(capability).get(feature_name)
    return {
        "feature": feature_name,
        "option": option_name,
        "feature_label": _feature_label(feature, feature_name),
        "option_label": _option_label(feature, option_name),
        "reason": reason,
    }


def describe_changes(capability: dict[str, Any], asked: list[dict[str, str]], base_xml: str, merged_xml: str) -> tuple[list[dict[str, str]], list[str]]:
    """What the driver kept, and a sentence for each setting it had to change."""
    merged = parse_ticket_choices(merged_xml)
    base = parse_ticket_choices(base_xml)
    if not merged:
        return [dict(item) for item in asked], []
    by_name = _feature_by_name(capability)
    kept: list[dict[str, str]] = []
    sentences: list[str] = []
    asked_names: set[str] = set()
    for item in asked:
        feature_name = str(item.get("feature") or "")
        asked_names.add(feature_name)
        asked_option = str(item.get("option") or "")
        actual = merged.get(feature_name, "")
        if actual and actual != asked_option:
            feature = by_name.get(feature_name)
            label = _feature_label(feature, feature_name)
            before = _option_label(feature, asked_option)
            after = _option_label(feature, actual)
            reason = _booklet_reason(feature_name, asked)
            sentences.append(f"The driver changed {label} from {before} to {after}{reason}.")
            kept.append(_choice_row(capability, feature_name, actual, str(item.get("reason") or "")))
        else:
            kept.append(dict(item))
    for feature_name, actual in merged.items():
        if feature_name in asked_names or feature_name not in by_name:
            continue
        previous = base.get(feature_name, "")
        if not previous or previous == actual:
            continue
        feature = by_name[feature_name]
        label = _feature_label(feature, feature_name)
        before = _option_label(feature, previous)
        after = _option_label(feature, actual)
        reason = _booklet_reason(feature_name, asked)
        sentences.append(f"The driver changed {label} from {before} to {after}{reason}.")
        kept.append(_choice_row(capability, feature_name, actual))
    return kept, sentences


def current_labels(queue: str, capability: dict[str, Any]) -> dict[str, str]:
    """Feature name to the label of the option this printer uses now."""
    if simulate() or not is_windows():
        chosen = _simulated_current(capability)
    else:
        try:
            from . import devmode
            blob, _registry = devmode.capture(queue)
            chosen = parse_ticket_choices(_devmode_ticket(queue, blob).decode("utf-8", "replace"))
        except (OSError, PrintTicketError):
            return {}
    labels: dict[str, str] = {}
    by_name = _feature_by_name(capability)
    for feature_name, option_name in chosen.items():
        feature = by_name.get(feature_name)
        if not feature or not option_name:
            continue
        labels[feature_name] = _option_label(feature, option_name)
    return labels


def _simulated_current(capability: dict[str, Any]) -> dict[str, str]:
    from . import devmode
    summary = devmode.describe(devmode.synthetic())
    paper = {"LETTER": "NorthAmericaLetter", "LEGAL": "NorthAmericaLegal", "A4": "ISOA4"}.get(summary["paper"], "")
    duplex = {
        "SIMPLEX": "OneSided",
        "DUPLEX_LONG_EDGE": "TwoSidedLongEdge",
        "DUPLEX_SHORT_EDGE": "TwoSidedShortEdge",
    }.get(summary["duplex"], "")
    color = "Monochrome" if summary["color_mode"] == "MONOCHROME" else "Color"
    return {
        "PageMediaSize": paper,
        "JobDuplexAllDocumentsContiguously": duplex,
        "PageOutputColor": color,
        "JobOutputColor": color,
        "DocumentOutputColor": color,
    }


def _stand_in(selected: list[dict[str, str]], base: bytes | None) -> bytes:
    from .devmode import synthetic

    color, duplex, paper = 2, 2, 1
    if base and len(base) >= 100:
        color = int.from_bytes(base[96:98], "little", signed=True) or color
        duplex = int.from_bytes(base[98:100], "little", signed=True) or duplex
        paper = int.from_bytes(base[82:84], "little", signed=True) or paper
    papers = {
        "NorthAmericaLetter": 1, "Letter": 1, "NorthAmericaLegal": 5, "Legal": 5,
        "ISOA4": 9, "NorthAmerica11x17": 17, "NorthAmericaTabloid": 3,
    }
    duplexes = {"OneSided": 1, "TwoSidedLongEdge": 2, "TwoSidedShortEdge": 3}
    for item in selected:
        option = item["option"]
        if item["feature"] in {"PageOutputColor", "JobOutputColor", "DocumentOutputColor"}:
            color = 1 if option in {"Monochrome", "Grayscale", "Black"} else 2
        elif item["feature"] == "JobDuplexAllDocumentsContiguously" and option in duplexes:
            duplex = duplexes[option]
        elif item["feature"] == "PageMediaSize" and option in papers:
            paper = papers[option]
    blob = bytearray(synthetic(color, duplex, paper))
    if base and len(base) > len(blob):
        public = len(blob) - len(b"TRAKORI-PRIVATE!!")
        extra = base[public:]
        blob = blob[:public] + bytearray(extra)
        blob[70:72] = len(extra).to_bytes(2, "little")
    return bytes(blob)


def _com_ready() -> None:
    import ctypes
    hr = ctypes.oledll.ole32.CoInitializeEx(None, 0)
    if hr not in (0, 1) and (hr & 0xFFFFFFFF) != 0x80010106:
        raise PrintTicketError("Windows did not start the driver settings reader.")


def _stream(payload: bytes | None = None):
    import ctypes
    stream = ctypes.c_void_p()
    hr = ctypes.oledll.ole32.CreateStreamOnHGlobal(None, True, ctypes.byref(stream))
    if hr:
        raise PrintTicketError("Windows did not prepare the driver settings.")
    if payload:
        _stream_write(stream, payload)
        _stream_seek(stream, 0)
    return stream


def _method(stream, index, prototype):
    import ctypes
    table = ctypes.cast(stream, ctypes.POINTER(ctypes.c_void_p))[0]
    slot = ctypes.cast(table, ctypes.POINTER(ctypes.c_void_p))[index]
    return prototype(slot)


def _stream_write(stream, payload: bytes) -> None:
    import ctypes
    written = ctypes.c_ulong(0)
    proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong))
    buf = ctypes.create_string_buffer(payload)
    hr = _method(stream, 4, proto)(stream, buf, len(payload), ctypes.byref(written))
    if hr:
        raise PrintTicketError("Windows did not accept the driver settings.")


def _stream_seek(stream, pos: int) -> None:
    import ctypes
    proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulonglong))
    hr = _method(stream, 5, proto)(stream, pos, 0, ctypes.byref(ctypes.c_ulonglong()))
    if hr:
        raise PrintTicketError("Windows did not accept the driver settings.")


def _stream_read(stream) -> bytes:
    import ctypes
    from ctypes import wintypes
    _stream_seek(stream, 0)

    class Stat(ctypes.Structure):
        _fields_ = [
            ("pwcsName", ctypes.c_void_p),
            ("type", wintypes.DWORD),
            ("cbSize", ctypes.c_ulonglong),
            ("mtime", wintypes.FILETIME),
            ("ctime", wintypes.FILETIME),
            ("atime", wintypes.FILETIME),
            ("grfMode", wintypes.DWORD),
            ("grfLocksSupported", wintypes.DWORD),
            ("clsid", ctypes.c_byte * 16),
            ("grfStateBits", wintypes.DWORD),
            ("reserved", wintypes.DWORD),
        ]

    stat = Stat()
    proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)
    hr = _method(stream, 12, proto)(stream, ctypes.byref(stat), 1)
    size = int(stat.cbSize) if not hr else 0
    if size <= 0 or size > 8_000_000:
        raise PrintTicketError("Windows returned driver settings TraKoRi could not read.")
    buf = ctypes.create_string_buffer(size)
    read = ctypes.c_ulong(0)
    read_proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong))
    hr = _method(stream, 3, read_proto)(stream, buf, size, ctypes.byref(read))
    if hr:
        raise PrintTicketError("Windows returned driver settings TraKoRi could not read.")
    return buf.raw[:read.value]


def _release(stream) -> None:
    import ctypes
    proto = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    _method(stream, 2, proto)(stream)


def _error_text(pointer) -> str:
    import ctypes
    if not pointer:
        return ""
    oleaut = ctypes.oledll.oleaut32
    oleaut.SysStringLen.argtypes = [ctypes.c_void_p]
    oleaut.SysStringLen.restype = ctypes.c_uint
    oleaut.SysFreeString.argtypes = [ctypes.c_void_p]
    count = oleaut.SysStringLen(pointer)
    text = ctypes.wstring_at(pointer, count) if count else ""
    oleaut.SysFreeString(pointer)
    return " ".join(text.split())


def _outcome(hr: int, pointer, fallback: str) -> int:
    code = 0 if hr is None else int(hr) & 0xFFFFFFFF
    if code in (0, 0x00040001, 0x00040002):
        if pointer:
            _error_text(pointer)
        return code
    detail = _error_text(pointer) if pointer else ""
    raise PrintTicketError(detail or fallback)


def _check(hr: int, pointer, fallback: str) -> None:
    _outcome(hr, pointer, fallback)


def _provider(queue: str):
    import ctypes
    from ctypes import wintypes
    library = ctypes.WinDLL("prntvpt.dll")
    library.PTOpenProvider.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    library.PTOpenProvider.restype = ctypes.c_long
    library.PTCloseProvider.argtypes = [ctypes.c_void_p]
    library.PTCloseProvider.restype = ctypes.c_long
    handle = ctypes.c_void_p()
    hr = library.PTOpenProvider(queue, 1, ctypes.byref(handle))
    if hr or not handle.value:
        raise PrintTicketError("Create the shared printer first. Windows could not open that driver.")
    return library, handle


_EMPTY_TICKET = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    f'<psf:PrintTicket xmlns:psf="{PSF}" xmlns:psk="{PSK}" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
    'xmlns:xsd="http://www.w3.org/2001/XMLSchema" version="1"/>'
).encode("utf-8")


def _windows_capabilities(queue: str) -> str:
    """Read the driver's settings from an empty ticket, not from the printer's current defaults."""
    try:
        return _read_capabilities(queue, neutral=True)
    except PrintTicketError:
        return _read_capabilities(queue, neutral=False)


def _read_capabilities(queue: str, neutral: bool) -> str:
    import ctypes
    _com_ready()
    library, handle = _provider(queue)
    stream = _stream()
    basis = _stream(_EMPTY_TICKET) if neutral else None
    error = ctypes.c_void_p()
    try:
        library.PTGetPrintCapabilities.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        library.PTGetPrintCapabilities.restype = ctypes.c_long
        hr = library.PTGetPrintCapabilities(handle, basis, stream, ctypes.byref(error))
        _check(hr, error.value if error else None, "Windows could not read this driver's settings.")
        return _stream_read(stream).decode("utf-8", "replace")
    finally:
        _release(stream)
        if basis is not None:
            _release(basis)
        library.PTCloseProvider(handle)


def _windows_convert(queue: str, capability: dict[str, Any], selected: list[dict[str, str]], ticket: str, base: bytes | None) -> tuple[bytes, list[str], list[dict[str, str]]]:
    import ctypes
    from ctypes import wintypes
    _com_ready()
    library, handle = _provider(queue)
    base_xml = _base_ticket(library, handle, base)
    base_stream = _stream(base_xml)
    delta = _stream(ticket.encode("utf-8"))
    merged = _stream()
    error = ctypes.c_void_p()
    try:
        library.PTMergeAndValidatePrintTicket.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
        ]
        library.PTMergeAndValidatePrintTicket.restype = ctypes.c_long
        hr = library.PTMergeAndValidatePrintTicket(handle, base_stream, delta, _JOB, merged, ctypes.byref(error))
        _outcome(hr, error.value if error else None, "This driver rejected that combination of settings.")
        merged_xml = _stream_read(merged)
        kept, changes = describe_changes(
            capability, selected, base_xml.decode("utf-8", "replace"), merged_xml.decode("utf-8", "replace"),
        )
        if not kept:
            raise PrintTicketError("This driver rejected that combination of settings.")
        result = _stream(merged_xml)
        try:
            library.PTConvertPrintTicketToDevMode.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
            ]
            library.PTConvertPrintTicketToDevMode.restype = ctypes.c_long
            library.PTReleaseMemory.argtypes = [ctypes.c_void_p]
            library.PTReleaseMemory.restype = ctypes.c_long
            size = ctypes.c_ulong(0)
            devmode = ctypes.c_void_p()
            error2 = ctypes.c_void_p()
            hr = library.PTConvertPrintTicketToDevMode(
                handle, result, _USER_DEFAULT, _JOB, ctypes.byref(size), ctypes.byref(devmode), ctypes.byref(error2),
            )
            _check(hr, error2.value if error2 else None, "This driver could not build those settings.")
            if not devmode.value or size.value < 100:
                raise PrintTicketError("This driver could not build those settings.")
            try:
                return bytes(ctypes.string_at(devmode.value, size.value)), changes, kept
            finally:
                library.PTReleaseMemory(devmode)
        finally:
            _release(result)
    finally:
        _release(base_stream)
        _release(delta)
        _release(merged)
        library.PTCloseProvider(handle)


def _devmode_ticket(queue: str, base: bytes) -> bytes:
    import ctypes
    _com_ready()
    library, handle = _provider(queue)
    try:
        return _base_ticket(library, handle, base)
    finally:
        library.PTCloseProvider(handle)


def _base_ticket(library, handle, base: bytes | None) -> bytes:
    import ctypes
    empty = _EMPTY_TICKET
    if not base:
        return empty
    stream = _stream()
    error = ctypes.c_void_p()
    try:
        library.PTConvertDevModeToPrintTicket.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
        ]
        library.PTConvertDevModeToPrintTicket.restype = ctypes.c_long
        buf = ctypes.create_string_buffer(base)
        hr = library.PTConvertDevModeToPrintTicket(handle, len(base), buf, _JOB, stream, ctypes.byref(error))
        if hr:
            _error_text(error.value if error else None)
            return empty
        return _stream_read(stream)
    except PrintTicketError:
        return empty
    finally:
        _release(stream)
