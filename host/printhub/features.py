"""
What Windows will show for each printer, and the lines CUPS needs in order to say so.

Windows' built-in driver asks CUPS. CUPS only understands a short list of standard
names (Duplex, InputSlot, ColorModel, and cupsFinishingTemplate). A Kyocera file
calls stapling KCStaple and the trays KCPaperSource, so CUPS skips them and Windows
never offers them. This module reads those vendor options and adds the standard
names beside them, without removing the original driver.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("printhub.features")

MARKER_BEGIN = "% TrakoRi-Windows-Begin"
MARKER_END = "% TrakoRi-Windows-End"

# Choice symbols CUPS already maps to a paper size Windows will offer.
_PAPER = (
    ("letter", "Letter"), ("legal", "Legal"), ("tabloid", "Tabloid"), ("ledger", "Tabloid"),
    ("executive", "Executive"), ("statement", "Statement"), ("folio", "Folio"),
    ("a3", "A3"), ("a4", "A4"), ("a5", "A5"), ("a6", "A6"),
    ("jisb4", "B4"), ("jisb5", "B5"), ("isob4", "B4"), ("isob5", "B5"), ("b4", "B4"), ("b5", "B5"),
    ("env10", "No. 10 envelope"), ("comm10", "No. 10 envelope"), ("monarch", "Monarch envelope"),
    ("envdl", "DL envelope"), ("dl", "DL envelope"),
)

# Finishing names Windows' built-in dialog actually offers. Fold and booklet are real
# IPP values, and we still pass them through, but that dialog does not show them.
_STAPLE_LABEL = {
    "staple": "one staple",
    "staple-top-left": "top left",
    "staple-top-right": "top right",
    "staple-bottom-left": "bottom left",
    "staple-bottom-right": "bottom right",
    "staple-dual-left": "two on the left",
    "staple-dual-top": "two on the top",
    "staple-dual-right": "two on the right",
    "staple-dual-bottom": "two on the bottom",
    "staple-triple-left": "three on the left",
    "staple-triple-top": "three on the top",
    "staple-triple-right": "three on the right",
    "staple-triple-bottom": "three on the bottom",
}
_PUNCH_LABEL = {
    "punch": "hole punch",
    "punch-dual-left": "two holes on the left",
    "punch-dual-top": "two holes on the top",
    "punch-dual-right": "two holes on the right",
    "punch-dual-bottom": "two holes on the bottom",
    "punch-triple-left": "three holes on the left",
    "punch-triple-top": "three holes on the top",
    "punch-triple-right": "three holes on the right",
    "punch-triple-bottom": "three holes on the bottom",
    "punch-quad-left": "four holes on the left",
    "punch-quad-top": "four holes on the top",
    "punch-quad-right": "four holes on the right",
    "punch-quad-bottom": "four holes on the bottom",
}
_WINDOWS_FINISHING = {**_STAPLE_LABEL, **_PUNCH_LABEL}


@dataclass
class Choice:
    symbol: str
    human: str
    code: str


@dataclass
class Option:
    name: str
    human: str
    kind: str
    jcl: bool
    default: str
    choices: list[Choice] = field(default_factory=list)


@dataclass
class WindowsView:
    shown: list[str]
    filled: list[str]
    passed: list[str]
    withheld: list[str]
    ppd: str | None = None


def _blob(*parts: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", " ".join(parts).lower()).strip()


def _human(symbol: str, label: str) -> str:
    text = (label or symbol).replace("/", " ").replace(":", " ").replace('"', " ").strip()
    text = re.sub(r"\s+", " ", text)
    return text or symbol


def _ppd_quote(code: str) -> str:
    plain = code.replace("\r", "").replace("\n", "").replace('""', '"')
    return plain.replace('"', '""')


def _paper(symbol: str) -> str | None:
    norm = re.sub(r"[^a-z0-9]", "", symbol.lower())
    for key, label in _PAPER:
        if norm == key or (len(key) >= 2 and norm.endswith(key)):
            return label
    return None


def _kind(name: str, human: str) -> str:
    blob = _blob(name, human)
    if re.search(r"\b(staple|stitch)\b", blob) and not re.search(r"\b(fold|booklet|saddle)\b", blob):
        return "staple"
    if re.search(r"\b(punch|hole)\b", blob):
        return "punch"
    if re.search(r"\bfold\b", blob):
        return "fold"
    if re.search(r"\b(booklet|saddle)\b", blob):
        return "booklet"
    if re.search(r"\b(inputslot|papersource|paperfeed|mediasource|trayselect|papercassette|papersource)\b", blob) \
            or "paper source" in blob or "paper feed" in blob:
        return "tray"
    if "outputbin" in blob or "output bin" in blob:
        return "output"
    if re.search(r"\b(duplex|twosided|doubleside)\b", blob) or "two sided" in blob:
        return "duplex"
    if re.search(r"\b(colormodel|colormode|colourmodel|colourmode|printcolor|printcolour)\b", blob) or blob in ("color", "colour"):
        return "color"
    if name.lower() == "pagesize" or "paper size" in blob:
        return "size"
    if "mediatype" in blob or "media type" in blob or "paper type" in blob:
        return "media"
    if name.lower() == "resolution" or "print quality" in blob:
        return "quality"
    return "other"


def _off(symbol: str, human: str) -> bool:
    return bool(re.search(r"\b(none|off|false|disable|not installed|no staple|no punch|no fold)\b", _blob(symbol, human)))


def _installable(choices: list[Choice]) -> bool:
    if not choices:
        return False
    blobs = [_blob(c.symbol, c.human) for c in choices]
    return all(re.search(r"\b(installed|not installed|true|false|yes|no|none)\b", b) for b in blobs) \
        and any("install" in b for b in blobs)


def _finishing(kind: str, symbol: str, human: str) -> str | None:
    if _off(symbol, human):
        return None
    blob = _blob(symbol, human)
    compact = _compact(symbol, human)
    if kind == "staple":
        left, right = "left" in compact, "right" in compact
        top = "top" in compact or "upper" in compact
        bottom = "bottom" in compact or "lower" in compact
        triple = bool(re.search(r"(3|triple|three)", blob))
        dual = bool(re.search(r"(2|dual|double|two)", blob))
        if triple and left:
            return "staple-triple-left"
        if triple and right:
            return "staple-triple-right"
        if triple and top:
            return "staple-triple-top"
        if triple and bottom:
            return "staple-triple-bottom"
        if dual and left:
            return "staple-dual-left"
        if dual and right:
            return "staple-dual-right"
        if dual and top:
            return "staple-dual-top"
        if dual and bottom:
            return "staple-dual-bottom"
        if top and left:
            return "staple-top-left"
        if top and right:
            return "staple-top-right"
        if bottom and left:
            return "staple-bottom-left"
        if bottom and right:
            return "staple-bottom-right"
        if left:
            return "staple-top-left"
        if right:
            return "staple-top-right"
        if top:
            return "staple-top-left"
        if bottom:
            return "staple-bottom-left"
        return "staple"
    if kind == "punch":
        left, right = "left" in compact, "right" in compact
        top = ("top" in compact or "upper" in compact) and not left
        bottom = ("bottom" in compact or "lower" in compact) and not left
        if not re.search(r"(2|3|4|dual|double|two|triple|three|quad|four|left|right|top|bottom)", blob):
            return "punch"
        count = "dual"
        if re.search(r"(4|quad|four)", blob):
            count = "quad"
        elif re.search(r"(3|triple|three)", blob):
            count = "triple"
        edge = "left"
        if right:
            edge = "right"
        elif top:
            edge = "top"
        elif bottom:
            edge = "bottom"
        return f"punch-{count}-{edge}"
    if kind == "fold":
        if "accordion" in blob:
            return "fold-accordion"
        if "engineering" in blob:
            return "fold-engineering-z"
        if "double gate" in blob:
            return "fold-double-gate"
        if "gate" in blob:
            return "fold-gate"
        if re.search(r"\b(half|bifold|bi fold)\b", blob):
            return "fold-half"
        if re.search(r"\b(letter|cfold|tri)\b", blob):
            return "fold-letter"
        if re.search(r"\bz\b|zig", blob):
            return "fold-z"
        return "fold"
    if kind == "booklet":
        if "saddle" in blob:
            return "saddle-stitch"
        return "booklet-maker"
    return None


def _compact(symbol: str, human: str) -> str:
    return re.sub(r"[^a-z0-9]", "", f"{symbol} {human}".lower())


def _duplex_symbol(symbol: str, human: str) -> str | None:
    if _off(symbol, human):
        return "None"
    compact = _compact(symbol, human)
    blob = _blob(symbol, human)
    if "simplex" in compact or "onesided" in compact:
        return "None"
    if "notumble" in compact or "longedge" in compact or "longside" in compact or "longedge" in blob:
        return "DuplexNoTumble"
    if "tumble" in compact or "shortedge" in compact or "shortside" in compact:
        return "DuplexTumble"
    if "long" in blob:
        return "DuplexNoTumble"
    if "short" in blob:
        return "DuplexTumble"
    if re.search(r"\b(duplex|two sided|on|yes)\b", blob):
        return "DuplexNoTumble"
    return None


def _color_symbol(symbol: str, human: str) -> str | None:
    compact = _compact(symbol, human)
    if any(word in compact for word in ("gray", "grey", "black", "mono")):
        return "Gray"
    if any(word in compact for word in ("rgb", "cmyk", "color", "colour")):
        return "RGB"
    return None


def _tray_symbol(symbol: str, human: str) -> str | None:
    blob = _blob(symbol, human)
    if re.search(r"\b(auto|default|printer)\b", blob):
        return "Auto"
    if re.search(r"\b(bypass|multipurpose|mpt|mp)\b", blob):
        return "MultiPurpose"
    if "manual" in blob:
        return "Manual"
    if "envelope" in blob:
        return "Envelope"
    if re.search(r"\b(large|lct)\b", blob):
        return "LargeCapacity"
    match = re.search(r"\b(?:tray|cassette|pf|drawer|bin)\s*(\d+)\b", blob) or re.search(r"\b(\d+)\b", blob)
    if match and 1 <= int(match.group(1)) <= 20:
        return f"Tray{int(match.group(1))}"
    return None


def _strip(text: str) -> str:
    return re.sub(rf"(?ms)^{re.escape(MARKER_BEGIN)}\n.*?^{re.escape(MARKER_END)}\n?", "", text).rstrip() + "\n"


def _existing_templates(text: str) -> set[str]:
    return set(re.findall(r"^\*cupsFinishingTemplate\s+([^/\s:]+)", text, re.M))


def parse_options(text: str) -> list[Option]:
    options: list[Option] = []
    current: Option | None = None
    for raw in text.splitlines():
        line = raw.strip()
        opened = re.match(r"^\*(JCL)?OpenUI\s+\*([^/:]+)(?:/([^:]*))?\s*:\s*(\S+)", line)
        if opened:
            name = opened.group(2).strip()
            human = _human(name, (opened.group(3) or "").strip())
            current = Option(name=name, human=human, kind=_kind(name, human), jcl=bool(opened.group(1)),
                             default="", choices=[])
            continue
        if current and re.match(rf"^\*(?:JCL)?CloseUI:\s+\*{re.escape(current.name)}\b", line):
            if current.choices and not _installable(current.choices):
                options.append(current)
            current = None
            continue
        if current is None:
            continue
        default = re.match(rf"^\*Default{re.escape(current.name)}:\s*(\S+)", line)
        if default:
            current.default = default.group(1)
            continue
        choice = re.match(rf"^\*{re.escape(current.name)}\s+([^/\s:]+)(?:/([^:]*))?\s*:\s*\"(.*)\"\s*$", line)
        if choice:
            symbol = choice.group(1)
            current.choices.append(Choice(symbol=symbol, human=_human(symbol, (choice.group(2) or "").strip()),
                                          code=choice.group(3)))
    return options


def _emit_option(name: str, human: str, jcl: bool, default: str, choices: list[tuple[str, str, str]]) -> list[str]:
    opener = "JCLOpenUI" if jcl else "OpenUI"
    closer = "JCLCloseUI" if jcl else "CloseUI"
    section = "JCLSetup" if jcl else "AnySetup"
    lines = [f"*{opener} *{name}/{human}: PickOne", f"*OrderDependency: 200 {section} *{name}",
             f"*Default{name}: {default}"]
    for symbol, label, code in choices:
        lines.append(f'*{name} {symbol}/{_human(symbol, label)}: "{_ppd_quote(code)}"')
    lines.append(f"*{closer}: *{name}")
    return lines


def _join(title: str, items: list[str]) -> str:
    cleaned = []
    for item in items:
        if item and item not in cleaned:
            cleaned.append(item)
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return f"{title}: {cleaned[0]}"
    if len(cleaned) == 2:
        return f"{title}: {cleaned[0]} and {cleaned[1]}"
    return f"{title}: {', '.join(cleaned[:-1])}, and {cleaned[-1]}"


def inspect_ppd(text: str) -> WindowsView:
    """Read a driver file and build both the Windows list and the CUPS translation."""
    original = _strip(text)
    options = parse_options(original)
    by_name = {o.name.lower(): o for o in options}
    templates = _existing_templates(original)
    shown_staple: list[str] = []
    shown_punch: list[str] = []
    filled: list[str] = []
    passed: list[str] = []
    withheld: list[str] = []
    extra: list[str] = []

    def remember(kind_map: dict[str, str], template: str, bucket: list[str]) -> None:
        label = kind_map.get(template)
        if label and label not in bucket:
            bucket.append(label)

    for name in templates:
        remember(_STAPLE_LABEL, name, shown_staple)
        remember(_PUNCH_LABEL, name, shown_punch)

    native_duplex = by_name.get("duplex")
    native_color = by_name.get("colormodel")
    native_tray = by_name.get("inputslot")
    native_size = by_name.get("pagesize")
    native_media = by_name.get("mediatype")
    native_quality = by_name.get("resolution")

    sides: list[str] = []
    if native_duplex:
        slots = {_duplex_symbol(c.symbol, c.human) for c in native_duplex.choices}
        if "None" in slots:
            sides.append("one-sided")
        if "DuplexNoTumble" in slots:
            sides.append("two-sided on the long edge")
        if "DuplexTumble" in slots:
            sides.append("two-sided on the short edge")

    colors: list[str] = []
    if native_color:
        slots = {_color_symbol(c.symbol, c.human) for c in native_color.choices}
        if "RGB" in slots:
            colors.append("color")
        if "Gray" in slots:
            colors.append("black and white")
    elif re.search(r"^\*ColorDevice:\s*True", original, re.M | re.I):
        colors.append("color")

    papers: list[str] = []
    hidden_papers: list[str] = []
    if native_size:
        for choice in native_size.choices:
            label = _paper(choice.symbol)
            if label and label not in papers:
                papers.append(label)
            elif not label:
                hidden_papers.append(choice.human)

    trays: list[str] = []
    if native_tray:
        trays = [c.human for c in native_tray.choices if not _off(c.symbol, c.human)]

    media: list[str] = []
    if native_media:
        media = [c.human for c in native_media.choices][:8]

    quality: list[str] = []
    if native_quality:
        quality = [c.human for c in native_quality.choices][:6]

    translated_tray = False
    translated_color = False
    translated_duplex = False

    for option in options:
        if option.kind == "tray" and native_tray is None and not translated_tray:
            rows = []
            for choice in option.choices:
                symbol = _tray_symbol(choice.symbol, choice.human)
                if not symbol or any(row[0] == symbol for row in rows):
                    continue
                rows.append((symbol, choice.human, choice.code))
                filled.append(f"{choice.human} — the driver calls this {option.name}")
            if rows:
                default = next((row[0] for row in rows if row[0] == "Auto"), rows[0][0])
                extra += _emit_option("InputSlot", "Paper tray", option.jcl, default, rows)
                trays = [row[1] for row in rows]
                translated_tray = True
                continue
        if option.kind == "color" and native_color is None and not translated_color:
            rows = []
            for choice in option.choices:
                symbol = _color_symbol(choice.symbol, choice.human)
                if not symbol or any(row[0] == symbol for row in rows):
                    continue
                label = "Black and white" if symbol == "Gray" else "Color"
                rows.append((symbol, label, choice.code))
                filled.append(f"{label} — the driver calls this {option.name}, {choice.human}")
            if len(rows) >= 1:
                default = "RGB" if any(row[0] == "RGB" for row in rows) else rows[0][0]
                extra += _emit_option("ColorModel", "Color", option.jcl, default, rows)
                colors = []
                if any(row[0] == "RGB" for row in rows):
                    colors.append("color")
                if any(row[0] == "Gray" for row in rows):
                    colors.append("black and white")
                translated_color = True
                continue
        if option.kind == "duplex" and native_duplex is None and not translated_duplex:
            rows = []
            labels = {"None": "Off", "DuplexNoTumble": "Long edge", "DuplexTumble": "Short edge"}
            for choice in option.choices:
                symbol = _duplex_symbol(choice.symbol, choice.human)
                if not symbol or any(row[0] == symbol for row in rows):
                    continue
                rows.append((symbol, labels[symbol], choice.code))
                word = {"None": "One-sided", "DuplexNoTumble": "Two-sided on the long edge",
                        "DuplexTumble": "Two-sided on the short edge"}[symbol]
                filled.append(f"{word} — the driver calls this {option.name}, {choice.human}")
            if rows:
                default = "DuplexNoTumble" if any(row[0] == "DuplexNoTumble" for row in rows) else rows[0][0]
                extra += _emit_option("Duplex", "Two-sided", option.jcl, default, rows)
                sides = []
                if any(row[0] == "None" for row in rows):
                    sides.append("one-sided")
                if any(row[0] == "DuplexNoTumble" for row in rows):
                    sides.append("two-sided on the long edge")
                if any(row[0] == "DuplexTumble" for row in rows):
                    sides.append("two-sided on the short edge")
                translated_duplex = True
                continue
        if option.kind in ("staple", "punch", "fold", "booklet"):
            added_here = False
            for choice in option.choices:
                template = _finishing(option.kind, choice.symbol, choice.human)
                if not template or template in templates or re.search(r'[\s="]', choice.symbol):
                    continue
                templates.add(template)
                extra.append(f'*cupsFinishingTemplate {template}/{_human(template, choice.human)}: "{option.name}={choice.symbol}"')
                if template in _WINDOWS_FINISHING:
                    filled.append(f"{_WINDOWS_FINISHING[template].capitalize()} — the driver calls this {option.name}, {choice.human}")
                    remember(_STAPLE_LABEL, template, shown_staple)
                    remember(_PUNCH_LABEL, template, shown_punch)
                else:
                    passed.append(f"{choice.human} — passed to the printer, and left out of the Windows dialog")
                added_here = True
            if added_here:
                continue
        if option.kind == "size":
            continue
        if option.kind == "tray" and translated_tray:
            continue
        if option.kind == "color" and (native_color or translated_color):
            continue
        if option.kind == "duplex" and (native_duplex or translated_duplex):
            continue
        if option.kind == "media" and native_media is option:
            continue
        if option.kind == "quality" and native_quality is option:
            continue
        title = option.human or option.name
        labels = [c.human for c in option.choices if not _off(c.symbol, c.human)][:6]
        withheld.append(f"{title}: {', '.join(labels)}" if labels else title)

    if hidden_papers:
        withheld.append("Other paper sizes Windows usually hides: " + ", ".join(hidden_papers[:8]))

    shown = ["Copies", "Portrait or landscape", "Pages per sheet"]
    color_line = _join("Color", colors).replace("Color: ", "", 1) if colors else ""
    if colors == ["color", "black and white"]:
        color_line = "Color and black and white"
    elif colors == ["color"]:
        color_line = "Color"
    elif colors == ["black and white"]:
        color_line = "Black and white"
    if color_line:
        shown.append(color_line)
    side_line = _join("Sides", sides)
    if side_line:
        shown.append(side_line.replace("Sides: ", "", 1).capitalize())
    paper_line = _join("Paper", papers)
    if paper_line:
        shown.append(paper_line)
    tray_line = _join("Trays", trays)
    if tray_line:
        shown.append(tray_line)
    if media:
        shown.append(_join("Paper type", media))
    if quality:
        shown.append(_join("Quality", quality))
    if shown_staple:
        shown.append(_join("Staple", shown_staple))
    if shown_punch:
        shown.append(_join("Hole punch", shown_punch))

    ppd = None
    if extra:
        ppd = original.rstrip() + "\n\n" + MARKER_BEGIN + "\n" + "\n".join(extra) + "\n" + MARKER_END + "\n"
    return WindowsView(shown=shown, filled=filled, passed=passed, withheld=withheld[:40], ppd=ppd)


def materialize(path: str | Path | None) -> str | None:
    """Write the translated driver next to the original. CUPS keeps using the original names too."""
    if not path:
        return path
    source = Path(path)
    if not source.is_file():
        return str(source)
    try:
        from .drivers import read_ppd_bytes
        text = read_ppd_bytes(source).decode("latin-1", "replace")
        view = inspect_ppd(text)
    except OSError:
        log.info("could not read %s", source)
        return str(source)
    if not view.ppd:
        return str(source)
    target = Path(str(source) + ".trakori.ppd")
    try:
        target.write_text(view.ppd, encoding="latin-1", errors="replace")
    except OSError:
        log.info("could not write the Windows translation for %s", source)
        return str(source)
    return str(target)


def report_for_printer(printer: dict) -> dict:
    """The Features page row for one printer."""
    name = printer.get("name") or "Printer"
    device = printer.get("make_model") or printer.get("driver_name") or ""
    full = (printer.get("client_mode") or "simple") == "full" or printer.get("driver") == "raw"
    if full:
        return {"name": name, "device": device, "note":
                "Windows shows the manufacturer's full dialog, including stapling and trays. "
                "The computer uses that driver, so this translation is not applied.",
                "shown": [], "filled": [], "passed": [], "withheld": []}
    driver = printer.get("driver") or ""
    if driver == "everywhere":
        return {"name": name, "device": device, "note":
                "Windows shows whatever this copier reports on its own. That is usually copies, color, "
                "paper size, and one-sided or two-sided. TrakoRi can add staple, hole punch, and trays "
                "when the printer uses a driver file from the Drivers page.",
                "shown": [], "filled": [], "passed": [], "withheld": []}
    if driver in ("generic-ps", "generic-pcl"):
        return {"name": name, "device": device, "note":
                "This printer uses a generic driver. Windows shows copies, orientation, pages per sheet, "
                "common paper sizes, and one-sided or two-sided printing. The generic driver has no staple, "
                "hole punch, or tray list for TrakoRi to add.",
                "shown": ["Copies", "Portrait or landscape", "Pages per sheet",
                          "One-sided and two-sided", "Paper: Letter, Legal, Tabloid, A3, A4, and A5"],
                "filled": [], "passed": [], "withheld": []}
    if driver == "model":
        return {"name": name, "device": device, "note":
                "This printer uses a built-in driver. Windows shows the standard options that driver already "
                "declares. TrakoRi can add staple, hole punch, and trays when the printer uses a driver file "
                "from the Drivers page.",
                "shown": [], "filled": [], "passed": [], "withheld": []}
    path = printer.get("ppd_path") or ""
    if driver != "ppd" or not path or not Path(path).is_file():
        return {"name": name, "device": device, "note":
                "The driver file for this printer is missing, so TrakoRi cannot tell which options Windows will show.",
                "shown": [], "filled": [], "passed": [], "withheld": []}
    from .drivers import read_ppd_bytes
    view = inspect_ppd(read_ppd_bytes(path).decode("latin-1", "replace"))
    note = "Windows' built-in dialog will show this list after Add device."
    if view.filled:
        note = "Windows' built-in dialog will show this list after Add device. TrakoRi added the items CUPS would have skipped."
    return {"name": name, "device": device, "note": note, "shown": view.shown, "filled": view.filled,
            "passed": view.passed, "withheld": view.withheld}
