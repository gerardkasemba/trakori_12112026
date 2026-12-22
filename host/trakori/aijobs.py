"""Plain-language job setup.

A described job, or a picture of an old driver, may only choose settings the
destination driver already offers. The choice is then handed to Windows.
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from . import booklet, devmode, printticket, secretsbox
from .config import is_windows
from .fingerprint import clean_share_name

_MODES = {"BYOK", "LOCAL_OLLAMA", "TRAKORI_MANAGED"}
_PROVIDERS = {
    "openai": {
        "label": "OpenAI",
        "address": "https://api.openai.com/v1",
        "text": "gpt-6-luna",
        "vision": "gpt-6-luna",
        "key_url": "https://platform.openai.com/api-keys",
        "guide_url": "https://platform.openai.com/docs/models",
        "key_label": "Get an OpenAI key",
        "guide_label": "See OpenAI models",
        "blurb": "Reads a written description and a picture of a driver window.",
    },
    "anthropic": {
        "label": "Anthropic",
        "address": "https://api.anthropic.com",
        "text": "claude-haiku-5-5",
        "vision": "claude-sonnet-5-5",
        "key_url": "https://platform.claude.com/keys/api-keys",
        "guide_url": "https://platform.claude.com/docs/en/get-api-key",
        "key_label": "Get an Anthropic key",
        "guide_label": "How Anthropic keys work",
        "blurb": "Uses a smaller model for a description and a larger one for a picture.",
    },
    "gemini": {
        "label": "Google Gemini",
        "address": "https://generativelanguage.googleapis.com/v1beta",
        "text": "gemini-3.5-flash-lite",
        "vision": "gemini-3.5-flash-lite",
        "key_url": "https://aistudio.google.com/apikey",
        "guide_url": "https://ai.google.dev/gemini-api/docs/models",
        "key_label": "Get a Gemini key",
        "guide_label": "See Gemini models",
        "blurb": "Reads a written description and a picture of a driver window.",
    },
    "openrouter": {
        "label": "OpenRouter",
        "address": "https://openrouter.ai/api/v1",
        "text": "openai/gpt-6-luna",
        "vision": "anthropic/claude-sonnet-5.5",
        "key_url": "https://openrouter.ai/keys",
        "guide_url": "https://openrouter.ai/models",
        "key_label": "Get an OpenRouter key",
        "guide_label": "See OpenRouter models",
        "blurb": "One key for models from several companies.",
    },
    "ollama": {
        "label": "Ollama on this network",
        "address": "http://127.0.0.1:11434/v1",
        "text": "llama3.2",
        "vision": "llama3.2-vision",
        "key_url": "https://ollama.com/download",
        "guide_url": "https://ollama.com/library",
        "key_label": "Download Ollama",
        "guide_label": "See models you can install",
        "blurb": "Runs on this computer. No key. Install Ollama, then install a model.",
    },
}
_MAX_IMAGE = 4_000_000
_SYSTEM = (
    "You configure one Windows print queue. "
    "Reply with one JSON object and no other text. "
    "Never reply with XML, code, or driver bytes. "
    "Use only feature and option names from the list. "
    "If a request is not in the list, omit it from selected_features and explain it in unsupported_requests. "
    '{"proposed_queue_name":"","selected_features":[{"feature":"","option":"","reason":""}],'
    '"unsupported_requests":[""],"human_summary":""}'
)


class JobError(Exception):
    pass


def provider_choices() -> list[dict[str, Any]]:
    choices = []
    for key, preset in _PROVIDERS.items():
        row = {"id": key}
        row.update(preset)
        choices.append(row)
    return choices


def settle_saved_model(db) -> None:
    """A retired or overloaded model name is replaced before the next request."""
    row = db.ai_config()
    if not row:
        return
    provider = str(row.get("provider_name") or "")
    if provider not in _PROVIDERS:
        return
    defaults = _PROVIDERS[provider]
    text_model = _live_model(str(row.get("text_model") or ""), defaults["text"])
    vision_model = _live_model(str(row.get("vision_model") or ""), defaults["vision"])
    if text_model == str(row.get("text_model") or "") and vision_model == str(row.get("vision_model") or ""):
        return
    db.save_ai_config(
        str(row.get("mode") or "BYOK"), provider,
        str(row.get("base_url") or defaults["address"]),
        row.get("encrypted_api_key"), text_model, vision_model,
    )


def public_config(db) -> dict[str, Any]:
    settle_saved_model(db)
    row = db.ai_config() or {}
    provider = str(row.get("provider_name") or "openai")
    if provider not in _PROVIDERS:
        provider = "openai"
    defaults = _PROVIDERS[provider]
    secret = ""
    blob = row.get("encrypted_api_key")
    if blob and is_windows():
        try:
            secret = secretsbox.unprotect(bytes(blob))
        except secretsbox.SecretError:
            secret = ""
    return {
        "mode": str(row.get("mode") or "BYOK"),
        "provider_name": provider,
        "base_url": str(row.get("base_url") or defaults["address"]),
        "has_stored_key": bool(blob),
        "masked_key": secretsbox.mask(secret),
        "text_model": _live_model(str(row.get("text_model") or ""), defaults["text"]),
        "vision_model": _live_model(str(row.get("vision_model") or ""), defaults["vision"]),
        "ready": str(row.get("mode") or "") == "LOCAL_OLLAMA" or bool(blob),
        "providers": provider_choices(),
    }


def save_connection(db, fields: dict[str, str]) -> str:
    mode = str(fields.get("mode") or "BYOK").strip()
    if mode == "TRAKORI_MANAGED":
        raise JobError("TraKoRi's own cloud is not connected on this computer. Use your own key, or a model on this network.")
    if mode not in _MODES:
        raise JobError("Choose your own key, or a model on this network.")
    provider = str(fields.get("provider_name") or "").strip().lower()
    if provider not in _PROVIDERS:
        raise JobError("Choose OpenAI, Anthropic, Gemini, OpenRouter, or Ollama.")
    if mode == "LOCAL_OLLAMA":
        provider = "ollama"
    defaults = _PROVIDERS[provider]
    if str(fields.get("use_preset") or "") == "1":
        base = defaults["address"]
        text_model = defaults["text"]
        vision_model = defaults["vision"]
    else:
        base = str(fields.get("base_url") or defaults["address"]).strip() or defaults["address"]
        text_model = _live_model(str(fields.get("text_model") or ""), defaults["text"])
        vision_model = _live_model(str(fields.get("vision_model") or ""), defaults["vision"])
    _check_address(base)
    typed = str(fields.get("api_key") or "").strip()
    current = db.ai_config() or {}
    blob = current.get("encrypted_api_key")
    secret = typed
    if not secret and blob:
        try:
            secret = secretsbox.unprotect(bytes(blob))
        except secretsbox.SecretError as exc:
            raise JobError(str(exc)) from exc
    if mode != "LOCAL_OLLAMA" and not secret:
        raise JobError("Type the key for this connection.")
    try:
        _handshake(provider, base, secret, text_model)
    except JobError:
        raise
    except Exception as exc:
        raise JobError(_plain_failure(str(exc), secret)) from exc
    try:
        stored = secretsbox.protect(secret) if secret else None
    except secretsbox.SecretError as exc:
        raise JobError(str(exc)) from exc
    db.save_ai_config(mode, provider, base, stored, text_model, vision_model)
    return "The connection answered. The key is encrypted on this computer." if secret else "The model on this network answered."


_REPLACED_MODELS = {
    "gpt-4o": "gpt-6-luna",
    "claude-3-5-haiku-latest": "claude-haiku-5-5",
    "claude-3-5-sonnet-latest": "claude-sonnet-5-5",
    "gemini-2.0-flash": "gemini-3.5-flash-lite",
    "gemini-2.0-flash-lite": "gemini-3.5-flash-lite",
    "gemini-4-hydrogen": "gemini-3.5-flash-lite",
    "openai/gpt-4o": "openai/gpt-6-luna",
    "anthropic/claude-3.5-sonnet": "anthropic/claude-sonnet-5.5",
}


def _live_model(name: str, fallback: str) -> str:
    picked = name.strip() or fallback
    return _REPLACED_MODELS.get(picked, picked)


def _check_address(base: str) -> None:
    parts = urlsplit(base)
    if parts.scheme not in {"https", "http"} or not parts.netloc:
        raise JobError("Type the full address of the model, starting with https:// or http://.")
    if parts.scheme == "http" and parts.hostname not in {"127.0.0.1", "localhost"} and not str(parts.hostname).startswith("10.") and not str(parts.hostname).startswith("192.168.") and not str(parts.hostname).startswith("172."):
        raise JobError("A key can only be sent to an https address, or to a model on this network.")


def _plain_failure(text: str, secret: str, status: int = 0) -> str:
    """A sentence for the page. A company's JSON reply must not be shown raw."""
    cleaned = text or ""
    if secret:
        cleaned = cleaned.replace(secret, "")
    cleaned = re.sub(r"sk-[A-Za-z0-9_\-]{8,}", "", cleaned)
    cleaned = re.sub(r"AIza[0-9A-Za-z_\-]{10,}", "", cleaned)
    message = ""
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start >= 0 and end > start:
        try:
            data = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            message = _error_message(data)
    if not message:
        flat = " ".join(cleaned.split())
        if flat and not flat.startswith("{") and not flat.startswith("["):
            message = flat
    lowered = message.lower()
    if status in {401, 403} or any(phrase in lowered for phrase in (
        "api key not valid", "invalid api key", "incorrect api key", "invalid_api_key", "permission denied",
    )):
        return "That key was refused. Create a new one from the link on this page."
    if "model" in lowered and any(word in lowered for word in ("not found", "does not exist", "not supported", "unknown", "invalid")):
        return "That company did not accept this model name. Choose the company again, or open Use a different address or model."
    if status == 429 or "rate limit" in lowered or "quota" in lowered or "billing" in lowered:
        return "That account could not run this check. Confirm it has credit, then try again."
    if status == 404:
        return "That address or model was not found. Choose the company again."
    if message and message.strip() not in {"{", "}"}:
        return message[:240]
    if status >= 400:
        return "The connection refused the check. Choose the company again, then save."
    return "The connection did not answer."


def _error_message(data: dict) -> str:
    error = data.get("error")
    if isinstance(error, str):
        return " ".join(error.split())
    if isinstance(error, dict):
        for key in ("message", "status"):
            value = error.get(key)
            if isinstance(value, str) and value.strip() and value.strip() not in {"{", "}"}:
                return " ".join(value.split())
    for key in ("message", "detail"):
        value = data.get(key)
        if isinstance(value, str) and value.strip() and value.strip() not in {"{", "}"}:
            return " ".join(value.split())
    return ""


def _handshake(provider: str, base: str, secret: str, model: str) -> None:
    if provider == "ollama":
        reply = httpx.get(base.rstrip("/") + "/models", timeout=8)
        if reply.status_code >= 400:
            raise JobError("The model on this network did not answer. Check the address.")
        return
    ask(provider, base, secret, model, "", "Reply with the single word ready.", None, timeout=20)


def _image_type(image: bytes) -> str:
    if image.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if image.startswith(b"\x89PNG"):
        return "image/png"
    raise JobError("Use a PNG or JPEG picture of the driver window.")


_QUIET_MODEL = {"gemini": "gemini-3.5-flash-lite"}


def _model_is_busy(text: str, status: int = 0) -> bool:
    lowered = (text or "").lower()
    return status in {503, 529} or any(phrase in lowered for phrase in ("high demand", "try again later", "overloaded", "unavailable"))


def ask(provider: str, base: str, secret: str, model: str, vision_model: str, prompt: str, image: bytes | None, timeout: int = 60) -> str:
    chosen = _live_model(vision_model if image else model, vision_model if image else model)
    if image and not chosen:
        raise JobError("This connection has no model that can read a picture.")
    kind = _image_type(image) if image else ""
    names = [chosen]
    quiet = _QUIET_MODEL.get(provider)
    if quiet and quiet != chosen:
        names.append(quiet)
    last = ""
    for name in names:
        try:
            return _ask_named(provider, base, secret, name, prompt, image, kind, timeout)
        except JobError as exc:
            last = str(exc)
            if not _model_is_busy(last):
                raise
    raise JobError("This model is busy right now. TraKoRi tried a quieter model too. Try Apply again in a minute.") from None


def _ask_named(provider: str, base: str, secret: str, model: str, prompt: str, image: bytes | None, kind: str, timeout: int) -> str:
    try:
        if provider == "anthropic":
            return _anthropic(base, secret, model, prompt, image, kind, timeout)
        if provider == "gemini":
            return _gemini(base, secret, model, prompt, image, kind, timeout)
        return _openai_compatible(base, secret, model, prompt, image, kind, timeout)
    except JobError:
        raise
    except Exception as exc:
        raise JobError(_plain_failure(str(exc), secret)) from exc


def _openai_compatible(base: str, secret: str, model: str, prompt: str, image: bytes | None, kind: str, timeout: int) -> str:
    content: Any = prompt
    if image:
        import base64
        content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{kind};base64," + base64.b64encode(image).decode("ascii")}},
        ]
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": content},
        ],
    }
    headers = {"content-type": "application/json"}
    if secret:
        headers["authorization"] = f"Bearer {secret}"
    reply = httpx.post(base.rstrip("/") + "/chat/completions", json=body, headers=headers, timeout=timeout)
    data = _json_body(reply, secret)
    try:
        return str(data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError) as exc:
        raise JobError("The model did not return a usable answer.") from exc


def _anthropic(base: str, secret: str, model: str, prompt: str, image: bytes | None, kind: str, timeout: int) -> str:
    import base64
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    if image:
        content.insert(0, {
            "type": "image",
            "source": {"type": "base64", "media_type": kind, "data": base64.b64encode(image).decode("ascii")},
        })
    reply = httpx.post(
        base.rstrip("/") + "/v1/messages",
        json={"model": model, "max_tokens": 1200, "system": _SYSTEM, "messages": [{"role": "user", "content": content}]},
        headers={"x-api-key": secret, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        timeout=timeout,
    )
    data = _json_body(reply, secret)
    try:
        return str(data["content"][0]["text"])
    except (KeyError, IndexError, TypeError) as exc:
        raise JobError("The model did not return a usable answer.") from exc


_SETTINGS_SCHEMA = {
    "type": "object",
    "properties": {
        "proposed_queue_name": {"type": "string"},
        "selected_features": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "feature": {"type": "string"},
                    "option": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["feature", "option"],
            },
        },
        "unsupported_requests": {"type": "array", "items": {"type": "string"}},
        "human_summary": {"type": "string"},
    },
    "required": ["selected_features"],
}


def _gemini_body(model: str, parts: list[dict[str, Any]], settings: bool) -> dict[str, Any]:
    body: dict[str, Any] = {"contents": [{"parts": parts}]}
    if not settings:
        return body
    config: dict[str, Any] = {
        "responseMimeType": "application/json",
        "responseJsonSchema": _SETTINGS_SCHEMA,
        "maxOutputTokens": 2048,
    }
    if "gemini-3" in model:
        config["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
    body["generationConfig"] = config
    return body


def _gemini_text(data: dict[str, Any]) -> str:
    parts = data["candidates"][0]["content"]["parts"]
    spoken = [
        str(part.get("text") or "")
        for part in parts
        if isinstance(part, dict) and not part.get("thought") and str(part.get("text") or "").strip()
    ]
    if not spoken:
        spoken = [
            str(part.get("text") or "")
            for part in parts
            if isinstance(part, dict) and str(part.get("text") or "").strip()
        ]
    if not spoken:
        raise KeyError("text")
    return "\n".join(spoken)


def _gemini(base: str, secret: str, model: str, prompt: str, image: bytes | None, kind: str, timeout: int) -> str:
    import base64
    parts: list[dict[str, Any]] = [{"text": _SYSTEM + "\n" + prompt}]
    if image:
        parts.append({"inline_data": {"mime_type": kind, "data": base64.b64encode(image).decode("ascii")}})
    settings = "Settings this driver offers:" in prompt
    url = f"{base.rstrip('/')}/models/{model}:generateContent"
    headers = {"x-goog-api-key": secret, "content-type": "application/json"}
    reply = httpx.post(url, json=_gemini_body(model, parts, settings), headers=headers, timeout=timeout)
    if settings and reply.status_code == 400:
        reply = httpx.post(url, json={"contents": [{"parts": parts}]}, headers=headers, timeout=timeout)
    data = _json_body(reply, secret)
    try:
        return _gemini_text(data)
    except (KeyError, IndexError, TypeError) as exc:
        raise JobError("The model did not return a usable answer.") from exc


def _json_body(reply: httpx.Response, secret: str) -> dict:
    if reply.status_code >= 400:
        raise JobError(_plain_failure(reply.text, secret, reply.status_code))
    try:
        data = reply.json()
    except json.JSONDecodeError as exc:
        raise JobError("The connection did not answer.") from exc
    if not isinstance(data, dict):
        raise JobError("The connection did not answer.")
    return data


def _json_objects(raw: str) -> list[str]:
    """Each complete {...} object, including ones that follow a thought."""
    found: list[str] = []
    start = None
    depth = 0
    in_string = False
    escape = False
    for index, char in enumerate(raw):
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
            continue
        if char == "{":
            if depth == 0:
                start = index
            depth += 1
        elif char == "}" and depth:
            depth -= 1
            if depth == 0 and start is not None:
                found.append(raw[start:index + 1])
                start = None
    return found


def parse_model(text: str) -> dict[str, Any]:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?", "", raw).strip()
        raw = re.sub(r"```$", "", raw).strip()
    if "<" in raw and ("PrintTicket" in raw or "psf:" in raw or raw.startswith("<?xml")):
        raise JobError("The model returned printer XML. That answer was rejected.")
    objects: list[dict[str, Any]] = []
    for piece in _json_objects(raw):
        try:
            data = json.loads(piece)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            objects.append(data)
    for data in objects:
        if any(key in data for key in ("selected_features", "unsupported_requests", "human_summary")):
            return data
    if len(objects) == 1:
        return objects[0]
    raise JobError("The model did not return the expected settings.")


def constrain(proposal: dict[str, Any], capability: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        item["name"]: {option["name"]: option for option in item["options"]}
        for item in capability.get("features") or []
    }
    labels = {item["name"]: item["display_name"] for item in capability.get("features") or []}
    selected: list[dict[str, str]] = []
    seen: set[str] = set()
    warnings: list[str] = []
    for item in proposal.get("unsupported_requests") or []:
        text = item.get("reason") if isinstance(item, dict) else str(item)
        text = " ".join(str(text or "").split())
        if text and "<" not in text:
            warnings.append(text[:240])
    for item in proposal.get("selected_features") or []:
        if not isinstance(item, dict):
            continue
        asked_feature = printticket.local_name(str(item.get("feature") or ""))
        asked_option = printticket.local_name(str(item.get("option") or ""))
        feature = asked_feature
        option = asked_option
        reason = " ".join(str(item.get("reason") or "").split())
        if "<" in reason or "psf:" in reason:
            reason = ""
        match = allowed.get(feature)
        if match is None:
            folded = {name.casefold(): name for name in allowed}
            feature = folded.get(feature.casefold(), "")
            match = allowed.get(feature)
        if not match:
            name = asked_feature or "That setting"
            detail = f"{name}: {asked_option}" if asked_option else name
            warnings.append(f"{detail} is not on this driver.")
            continue
        option_names = {name.casefold(): name for name in match}
        option = option_names.get(option.casefold(), option if option in match else "")
        if not option:
            warnings.append(f"{labels.get(feature, feature)} does not offer {asked_option or 'that choice'}.")
            continue
        if feature in seen:
            warnings.append(f"Only one choice is kept for {labels.get(feature, feature)}.")
            continue
        seen.add(feature)
        selected.append({
            "feature": feature,
            "option": option,
            "feature_label": labels.get(feature, feature),
            "option_label": match[option]["display_name"],
            "reason": reason[:240],
        })
    summary = " ".join(str(proposal.get("human_summary") or "").split())
    if "<" in summary or "psf:" in summary:
        summary = ""
    name = " ".join(str(proposal.get("proposed_queue_name") or "").split())
    return {"selected": selected, "warnings": warnings[:8], "summary": summary[:500], "queue_name": name[:80]}


def _prompt_for(capability: dict[str, Any], request: str, named: str) -> str:
    lines = [f"Requested printer name: {named}" if named else "The user has not chosen a printer name yet.", "Settings this driver offers:"]
    shown = printticket.present(capability)
    for feature in list(shown["primary"]) + list(shown["more"]):
        options = ", ".join(option["name"] for option in feature["options"])
        lines.append(f"- {feature['name']} ({feature['display_name']}): {options}")
    lines.append("Request:")
    lines.append(request[:4000])
    return "\n".join(lines)


def suggest(engine, printer_id: str, source: str, prompt: str, image: bytes | None, queue_name: str) -> dict[str, Any]:
    printer = engine.db.printer(printer_id)
    if not printer:
        raise JobError("That copier is not on this host.")
    words = " ".join(str(prompt or "").split())
    if image and len(image) > _MAX_IMAGE:
        raise JobError("That picture is too large. Use a screenshot under 4 MB.")
    if not words and not image:
        raise JobError("Describe the job, or attach a picture of the old driver.")
    view = public_config(engine.db)
    if not view["ready"]:
        raise JobError("Add an AI connection before describing a job. You can still pick the settings yourself.")
    if image and view["mode"] != "LOCAL_OLLAMA" and not view["has_stored_key"]:
        raise JobError("Add an AI connection that can read a picture.")
    capability = _capability(engine, printer, source)
    secret = _saved_secret(engine.db) if view["mode"] != "LOCAL_OLLAMA" else ""
    text = ask(
        view["provider_name"], view["base_url"], secret, view["text_model"], view["vision_model"],
        _prompt_for(capability, words or "Read the attached driver window and match it.", queue_name),
        image,
    )
    proposal = constrain(parse_model(text), capability)
    if not proposal["selected"] and not proposal["warnings"]:
        raise JobError("Nothing in that description matches a setting on this driver.")
    engine.db.add_ai_log(printer_id, words, proposal["selected"], proposal["warnings"], has_screenshot=bool(image))
    proposal["capability"] = capability
    return proposal


def apply_described(engine, printer_id: str, source: str, prompt: str, image: bytes | None, queue_name: str) -> dict[str, Any]:
    """Write every setting the description matched. Leave out anything this driver cannot do."""
    proposal = suggest(engine, printer_id, source, prompt, image, queue_name)
    selected = proposal["selected"]
    if not selected:
        proposal["done"] = []
        proposal["applied"] = False
        return proposal
    result = update(engine, printer_id, source, selected)
    proposal["done"] = result["selected"]
    proposal["applied"] = True
    if result.get("summary"):
        proposal["summary"] = result["summary"]
    for warning in result.get("warnings") or []:
        if warning not in proposal["warnings"]:
            proposal["warnings"].append(warning)
    proposal["warnings"] = proposal["warnings"][:8]
    return proposal


def create(engine, printer_id: str, source: str, queue_name: str, selected: list[dict[str, str]]) -> dict[str, Any]:
    printer = engine.db.printer(printer_id)
    if not printer:
        raise JobError("That copier is not on this host.")
    try:
        name = clean_share_name(queue_name)
    except ValueError as exc:
        message = str(exc)
        if message == "Type a share name.":
            message = "Type the name people will see."
        raise JobError(message) from exc
    share = source or str(printer.get("shared_name") or "")
    blob, registry, checked = _prepare(engine, printer, share, selected)
    try:
        result = engine.duplicate_queue(printer_id, name, prepared=blob, source_share=share)
    except ValueError as exc:
        raise JobError(str(exc)) from exc
    _remember_job(engine, result["shared_name"], registry, checked)
    engine.db.add_ai_log(
        printer_id, "", checked["selected"], checked["warnings"],
        applied=True, target_share=result["shared_name"],
    )
    engine.db.log(f"Added {result['shared_name']} from driver settings Windows accepted")
    result["summary"] = checked["summary"]
    result["warnings"] = checked["warnings"]
    result["selected"] = checked["selected"]
    result["changes"] = checked["changes"]
    result["sample"] = "Print a test booklet (4 pages) when you want to see the fold, the staple, and which side is up."
    return result


def update(engine, printer_id: str, source: str, selected: list[dict[str, str]]) -> dict[str, Any]:
    """Write the chosen settings onto the printer that is already shared."""
    printer = engine.db.printer(printer_id)
    if not printer:
        raise JobError("That copier is not on this host.")
    share = source or str(printer.get("shared_name") or "")
    blob, registry, checked = _prepare(engine, printer, share, selected)
    try:
        devmode.apply(share, blob)
        engine._remember_golden(printer, share, blob, registry)
    except (devmode.DevModeError, ValueError) as exc:
        raise JobError(str(exc)) from exc
    _remember_job(engine, share, registry, checked)
    engine.db.add_ai_log(
        printer_id, "", checked["selected"], checked["warnings"],
        applied=True, target_share=share,
    )
    engine.db.log(f"Updated {share} from driver settings Windows accepted")
    return {
        "shared_name": share,
        "summary": checked["summary"],
        "warnings": checked["warnings"],
        "selected": checked["selected"],
        "changes": checked["changes"],
    }


def saved_choices(db, share: str) -> list[dict[str, str]]:
    row = db.queue_profile_by_share(share)
    if not row:
        return []
    try:
        data = json.loads(str(row.get("driver_data_json") or "{}"))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []
    job = data.get("job")
    if not isinstance(job, dict):
        return []
    features = job.get("features")
    if not isinstance(features, list):
        return []
    chosen = []
    for item in features:
        if not isinstance(item, dict):
            continue
        feature = str(item.get("feature") or "")
        option = str(item.get("option") or "")
        if feature and option:
            chosen.append({"feature": feature, "option": option})
    return chosen


def sample(engine, printer_id: str, share: str) -> dict[str, Any]:
    printer = engine.db.printer(printer_id)
    if not printer:
        raise JobError("That copier is not on this host.")
    name = str(share or printer.get("shared_name") or "")
    engine._owned_share(printer, name)
    try:
        outcome = booklet.send(name)
    except RuntimeError as exc:
        raise JobError(str(exc)) from exc
    if outcome["sent"]:
        engine.db.log(f"Printed a 4-page finishing check on {name}")
    return {"status": "SENT" if outcome["sent"] else "READY", "pages": booklet.describe(), "share": name, "sent": outcome["sent"]}


def _saved_secret(db) -> str:
    row = db.ai_config() or {}
    blob = row.get("encrypted_api_key")
    if not blob:
        return ""
    try:
        return secretsbox.unprotect(bytes(blob))
    except secretsbox.SecretError as exc:
        raise JobError(str(exc)) from exc


def _capability(engine, printer: dict, source: str) -> dict[str, Any]:
    share = source or str(printer.get("shared_name") or "")
    try:
        engine._owned_share(printer, share)
    except ValueError as exc:
        raise JobError(str(exc)) from exc
    try:
        return printticket.read_capabilities(share)
    except printticket.PrintTicketError as exc:
        raise JobError(str(exc)) from exc


def _prepare(engine, printer: dict, share: str, selected: list[dict[str, str]]) -> tuple[bytes, dict, dict[str, Any]]:
    capability = _capability(engine, printer, share)
    checked = constrain({"selected_features": selected}, capability)
    if not checked["selected"]:
        raise JobError(checked["warnings"][0] if checked["warnings"] else "Choose at least one setting this driver offers.")
    try:
        base, registry = devmode.capture(share)
    except devmode.DevModeError:
        base, registry = b"", {}
    try:
        blob, changes, kept = printticket.apply_choices(share, capability, checked["selected"], base or None)
    except printticket.PrintTicketError as exc:
        raise JobError(str(exc)) from exc
    checked["selected"] = kept
    checked["changes"] = changes
    summary = _sentence(kept)
    if changes:
        summary = " ".join(changes) + " " + summary
    checked["summary"] = summary
    return blob, registry, checked


def _sentence(selected: list[dict[str, str]]) -> str:
    parts = [f"{item['feature_label']}: {item['option_label']}" for item in selected]
    return "This printer starts with " + "; ".join(parts) + "."


def _remember_job(engine, share: str, registry: dict, checked: dict) -> None:
    import json as _json
    row = engine.db.queue_profile_by_share(share)
    if not row:
        return
    try:
        data = _json.loads(str(row.get("driver_data_json") or "{}"))
    except _json.JSONDecodeError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    if not data and registry:
        data = dict(registry)
    data["job"] = {"summary": checked["summary"] or _sentence(checked["selected"]), "features": checked["selected"]}
    engine.db.x("UPDATE queue_profiles SET driver_data_json=? WHERE share_name=?", (_json.dumps(data, separators=(",", ":")), share))
