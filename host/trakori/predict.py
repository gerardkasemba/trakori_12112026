"""Days-left and life predictions from the copier's own meters.

A range is the result, never a calendar date. Rated page life is whatever
the dealer typed from the spec sheet. Empty means no prediction.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

_WINDOWS = (10, 20)
_MONTH = 21
_TONER_LEAD = 10
_PART_LEAD = 30
_FIELDS = (
    "lifetime_pages",
    "monthly_pages",
    "black_toner",
    "cyan_toner",
    "magenta_toner",
    "yellow_toner",
    "fuser",
    "belt_unit",
    "waste_toner",
    "maintenance_kit",
    "drum",
)
_TONER = {
    "black_toner": "Black toner",
    "cyan_toner": "Cyan toner",
    "magenta_toner": "Magenta toner",
    "yellow_toner": "Yellow toner",
}
_PARTS = (
    ("fuser", "Fuser"),
    ("belt_unit", "Transfer belt"),
    ("waste_toner", "Waste toner box"),
    ("maintenance_kit", "Maintenance kit"),
)


def blank_spec() -> dict[str, int | None]:
    return {key: None for key in _FIELDS}


def spec_from_form(form: Any) -> dict[str, int | None]:
    out = blank_spec()
    for key in _FIELDS:
        raw = str(form.get(key) or "").strip().replace(",", "")
        if not raw:
            continue
        if not raw.isdigit() or int(raw) <= 0:
            raise ValueError("Rated figures are whole numbers of pages, from the spec sheet.")
        out[key] = int(raw)
    return out


def parse_date(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        date.fromisoformat(text)
    except ValueError:
        raise ValueError("Use a real date.") from None
    return text


def _nth_weekday(year: int, month: int, n: int, weekday: int) -> date:
    start = date(year, month, 1)
    shift = (weekday - start.weekday()) % 7
    return start + timedelta(days=shift + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    if month == 12:
        cursor = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        cursor = date(year, month + 1, 1) - timedelta(days=1)
    while cursor.weekday() != weekday:
        cursor -= timedelta(days=1)
    return cursor


def us_holidays(year: int) -> set[date]:
    fixed = (
        date(year, 1, 1),
        date(year, 6, 19),
        date(year, 7, 4),
        date(year, 11, 11),
        date(year, 12, 25),
    )
    floating = (
        _nth_weekday(year, 1, 3, 0),
        _nth_weekday(year, 2, 3, 0),
        _last_weekday(year, 5, 0),
        _nth_weekday(year, 9, 1, 0),
        _nth_weekday(year, 10, 2, 0),
        _nth_weekday(year, 11, 4, 3),
    )
    observed = set()
    for day in fixed + floating:
        if day.weekday() == 5:
            observed.add(day - timedelta(days=1))
        elif day.weekday() == 6:
            observed.add(day + timedelta(days=1))
        else:
            observed.add(day)
    return observed


def is_working_day(day: date) -> bool:
    return day.weekday() < 5 and day not in us_holidays(day.year)


def working_days_between(start: date, end: date) -> int:
    if end <= start:
        return 0
    count = 0
    cursor = start
    while cursor < end:
        cursor += timedelta(days=1)
        if is_working_day(cursor):
            count += 1
    return count


def shift_working_days(day: date, back: int) -> date:
    cursor = day
    left = back
    while left > 0:
        cursor -= timedelta(days=1)
        if is_working_day(cursor):
            left -= 1
    return cursor


def _day(ts: float) -> date:
    return date.fromtimestamp(ts)


def _span(values: list[float]) -> tuple[int, int] | None:
    if not values:
        return None
    low, high = min(values), max(values)
    if high - low < 1:
        low *= 0.85
        high *= 1.15
    start = max(0, math.floor(low))
    end = max(start + 1, math.ceil(high))
    return start, end


def _page_span(values: list[float]) -> tuple[int, int] | None:
    if not values:
        return None
    low, high = min(values), max(values)
    if high - low < max(500.0, high * 0.05):
        low *= 0.85
        high *= 1.15
    if high >= 1000:
        start = int(round(low / 1000.0) * 1000)
        end = int(round(high / 1000.0) * 1000)
        if end <= start:
            end = start + 1000
        return start, end
    start = max(0, int(round(low)))
    end = max(start + 1, int(round(high)))
    return start, end


def _comma(value: int) -> str:
    return f"{value:,}"


def _round_pages(value: float) -> int:
    if value >= 1000:
        return int(round(value / 1000.0) * 1000)
    return max(0, int(round(value)))


def _reading(samples: list[dict[str, Any]], key: str, on_or_before: date) -> dict[str, Any] | None:
    best = None
    for item in samples:
        toner = item.get("toner") if isinstance(item.get("toner"), dict) else {}
        if not isinstance(toner.get(key), int):
            continue
        if _day(float(item["ts"])) > on_or_before:
            continue
        if best is None or float(item["ts"]) > float(best["ts"]):
            best = item
    return best


def _value(item: dict[str, Any] | None, key: str) -> int | None:
    if not item:
        return None
    toner = item.get("toner") if isinstance(item.get("toner"), dict) else {}
    value = toner.get(key)
    return int(value) if isinstance(value, int) else None


def _covered(samples: list[dict[str, Any]], today: date) -> int:
    days = [_day(float(item["ts"])) for item in samples if item.get("ts")]
    if not days:
        return 0
    return working_days_between(min(days), today)


def _page_rates(samples: list[dict[str, Any]], current: int | None, today: date) -> list[float]:
    if not isinstance(current, int):
        return []
    rates = []
    seen: set[float] = set()
    for window in _WINDOWS:
        prior = _reading(samples, "_pages", shift_working_days(today, window))
        if prior is None or float(prior["ts"]) in seen:
            continue
        span = working_days_between(_day(float(prior["ts"])), today)
        old = _value(prior, "_pages")
        if span < _WINDOWS[0] or old is None or current <= old:
            continue
        seen.add(float(prior["ts"]))
        rates.append((current - old) / span)
    return rates


def _toner_days(samples: list[dict[str, Any]], key: str, current: int, today: date) -> list[float]:
    found = []
    seen: set[float] = set()
    for window in _WINDOWS:
        prior = _reading(samples, key, shift_working_days(today, window))
        if prior is None or float(prior["ts"]) in seen:
            continue
        span = working_days_between(_day(float(prior["ts"])), today)
        old = _value(prior, key)
        if span < _WINDOWS[0] or old is None or old <= current:
            continue
        seen.add(float(prior["ts"]))
        found.append(current / ((old - current) / span))
    return found


def _history_note(covered: int) -> str:
    if covered <= 0:
        return "No daily reading yet. TraKoRi keeps one reading a day from the copier's own counter."
    if covered < _WINDOWS[0]:
        return (
            f"Readings cover {covered} working day{'s' if covered != 1 else ''}. "
            "Toner, parts, and monthly volume need about two weeks, and they settle over four."
        )
    if covered < _WINDOWS[1]:
        return f"Readings cover {covered} working days. Another week or two makes the range steadier."
    return f"Readings cover {covered} working days."


def _toner_rows(samples: list[dict[str, Any]], supplies: dict[str, Any], today: date) -> list[dict[str, Any]]:
    rows = []
    for key, label in _TONER.items():
        current = supplies.get(key)
        if not isinstance(current, int):
            continue
        days = _toner_days(samples, key, current, today)
        span = _span(days)
        if span is None:
            earlier = _reading(samples, key, today)
            old = _value(earlier, key)
            if isinstance(old, int) and old <= current and _covered(samples, today) >= _WINDOWS[0]:
                rows.append({"text": f"{label} is at {current}% and is not falling, so there is no days-left figure.", "act": False})
            else:
                rows.append({"text": f"{label} is at {current}%. Days left wait until the level has been falling for about two weeks.", "act": False})
            continue
        low, high = span
        text = f"{label} is at {current}%. About {low}–{high} working days at the recent rate."
        act = high <= _TONER_LEAD
        if act:
            text += " Ship it soon. The whole range is inside two weeks."
        rows.append({"text": text, "act": act, "supply": key, "days": low})
    if not rows:
        rows.append({"text": "No toner level yet. Days left appear after the level has been falling for about two weeks.", "act": False})
    return rows


def _part_label(key: str) -> str:
    if key.endswith("_drum"):
        color = key[: -len("_drum")].replace("_", " ").capitalize()
        return "Drum" if color == "Unit" else f"{color} drum"
    for name, label in _PARTS:
        if name == key:
            return label
    return key.replace("_", " ").capitalize()


def _rated_for(spec: dict[str, Any], key: str) -> int | None:
    if key.endswith("_drum"):
        value = spec.get("drum")
        return int(value) if isinstance(value, int) and value > 0 else None
    value = spec.get(key)
    return int(value) if isinstance(value, int) and value > 0 else None


def _part_rows(
    samples: list[dict[str, Any]],
    supplies: dict[str, Any],
    spec: dict[str, Any],
    rates: list[float],
) -> list[dict[str, Any]]:
    keys = [key for key in supplies if key.endswith("_drum") or key in {name for name, _label in _PARTS}]
    for name, _label in _PARTS:
        if name not in keys and isinstance(spec.get(name), int):
            keys.append(name)
    if isinstance(spec.get("drum"), int) and not any(key.endswith("_drum") for key in keys):
        keys.append("unit_drum")
    rows = []
    for key in keys:
        label = _part_label(key)
        percent = supplies.get(key)
        rated = _rated_for(spec, key)
        if not isinstance(percent, int):
            rows.append({"text": f"{label}: this copier is not reporting life left.", "act": False})
            continue
        if not rated:
            rows.append({"text": f"{label} is at {percent}%. Enter its rated page life to turn that into days.", "act": False})
            continue
        if not rates:
            rows.append({"text": f"{label} is at {percent}% of {_comma(rated)} pages. Days left wait for about two weeks of meter readings.", "act": False})
            continue
        remaining = percent / 100 * rated
        span = _span([remaining / rate for rate in rates])
        left = _comma(_round_pages(remaining))
        if span is None:
            continue
        low, high = span
        text = f"{label} is at {percent}%. About {left} pages left, about {low}–{high} working days at the recent page rate."
        act = high <= _PART_LEAD
        if act:
            text += " Plan it on the next visit."
        rows.append({"text": text, "act": act})
    if not rows:
        rows.append({"text": "No drum, fuser, belt, or waste-box level yet.", "act": False})
    return rows


def _age(in_service: str, today: date) -> str:
    if not in_service:
        return ""
    try:
        start = date.fromisoformat(in_service)
    except ValueError:
        return ""
    years = (today - start).days / 365.25
    if years < 1:
        return "under a year old"
    whole = max(1, int(round(years)))
    return "1 year old" if whole == 1 else f"{whole} years old"


def _life(total: int | None, spec: dict[str, Any], in_service: str, today: date) -> dict[str, Any]:
    if not isinstance(total, int):
        return {"text": "No meter reading yet, so life used cannot be worked out.", "act": False}
    rated = spec.get("lifetime_pages")
    if not isinstance(rated, int) or rated <= 0:
        return {"text": f"{_comma(total)} pages so far. Enter the rated lifetime from the spec sheet.", "act": False}
    percent = int(round(100 * total / rated))
    text = f"{percent}% of its rated life ({_comma(total)} pages of {_comma(rated)})."
    age = _age(in_service, today)
    if age:
        text += f" {age[0].upper() + age[1:]}."
    act = percent >= 75
    if act:
        text += " Worth starting a replacement conversation."
    return {"text": text, "act": act}


def _size(rates: list[float], spec: dict[str, Any]) -> dict[str, Any]:
    rated = spec.get("monthly_pages")
    if not isinstance(rated, int) or rated <= 0:
        return {"text": "Enter the recommended monthly volume from the spec sheet.", "act": False}
    if not rates:
        return {"text": f"Recommended volume is {_comma(rated)} pages a month. The office's own rate needs about two weeks of meter readings.", "act": False}
    span = _page_span([rate * _MONTH for rate in rates])
    if span is None:
        return {"text": f"Recommended volume is {_comma(rated)} pages a month.", "act": False}
    low, high = span
    mid = sum(rate * _MONTH for rate in rates) / len(rates)
    text = f"About {_comma(low)}–{_comma(high)} pages a month, against {_comma(rated)} recommended."
    if mid > rated * 1.25:
        return {"text": text + " This office is overworking it. A larger model is worth proposing at renewal.", "act": True}
    if mid < rated * 0.5:
        return {"text": text + " This office is using it lightly for this model.", "act": True}
    return {"text": text + " This is close to the volume the model is built for.", "act": False}


def _lease(lease_end: str, today: date) -> dict[str, Any]:
    if not lease_end:
        return {"text": "No lease end date yet.", "act": False}
    try:
        end = date.fromisoformat(lease_end)
    except ValueError:
        return {"text": "The lease date is not a real date.", "act": False}
    shown = end.strftime("%b %d, %Y")
    days = (end - today).days
    if days < 0:
        return {"text": f"The lease ended {shown}.", "act": True}
    if days <= 180:
        return {"text": f"The lease ends {shown}. That is close enough to start a replacement conversation.", "act": True}
    return {"text": f"The lease ends {shown}.", "act": False}


def _total(meters: list[dict[str, Any]]) -> int | None:
    for row in meters:
        if row.get("label") == "Total" and isinstance(row.get("pages"), int):
            return int(row["pages"])
    return None


def assess(
    samples: list[dict[str, Any]],
    supplies: dict[str, Any],
    meters: list[dict[str, Any]],
    spec: dict[str, Any] | None,
    in_service: str,
    lease_end: str,
    now: float,
) -> dict[str, Any]:
    today = _day(now)
    rated = spec or blank_spec()
    total = _total(meters)
    rates = _page_rates(samples, total, today)
    covered = _covered(samples, today)
    return {
        "history": _history_note(covered),
        "toner": _toner_rows(samples, supplies, today),
        "parts": _part_rows(samples, supplies, rated, rates),
        "life": _life(total, rated, in_service, today),
        "size": _size(rates, rated),
        "lease": _lease(lease_end, today),
        "reliability": (
            "Jams, service codes, and restarts are stored with each day's reading. "
            "A warning against this copier's own usual rate comes later, once that usual rate exists. "
            "Nothing here says a part is about to fail."
        ),
        "spec": {key: "" if rated.get(key) in (None, "") else str(rated.get(key)) for key in _FIELDS},
    }
