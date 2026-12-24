"""Automatic content translation through Doubao (Volcengine Ark).

News posts and clubs store per-locale overrides in their ``i18n`` JSON column.
Staff can fill those by hand; this module fills whatever is still missing by
asking Doubao, and records a source hash so an edited post is translated again
while unchanged text is never sent twice.

Translation is best-effort: a missing key, a timeout or a broken response never
blocks saving the post, the page simply shows the original language.
"""

from __future__ import annotations

import hashlib
import json
import logging
import urllib.error
import urllib.request

from app import config

logger = logging.getLogger(__name__)

# The plain columns hold English; these are the languages we fill automatically.
SOURCE_LOCALE = "en"
TARGET_LOCALES = ("ru", "zh")
LOCALE_NAMES = {"ru": "Russian", "zh": "Simplified Chinese", "en": "English"}

HASH_KEY = "_source_hash"
PROVIDER_KEY = "_provider"
PROVIDER_NAME = "doubao"


def enabled() -> bool:
    """Whether an API key and model are configured."""
    return bool(config.ARK_API_KEY and config.ARK_MODEL)


class TranslationError(RuntimeError):
    """The provider returned an unusable response."""


def translate_fields(values: dict[str, str], target: str) -> dict[str, str]:
    """Translate a group of fields from English into *target*.

    Returns a mapping with the same keys as *values*. Raises TranslationError
    when the provider cannot be reached or the answer is not usable JSON.
    """
    if not values:
        return {}

    body = {
        "model": config.ARK_MODEL,
        "temperature": 0.2,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You translate website content for a university club portal. "
                    f"Translate every value from {LOCALE_NAMES[SOURCE_LOCALE]} into "
                    f"{LOCALE_NAMES[target]}. Keep personal names, room codes, times, "
                    "numbers, links and emoji unchanged. Keep the tone friendly and "
                    "concise. Reply with a JSON object that uses exactly the same keys "
                    "as the input and contains nothing else."
                ),
            },
            {"role": "user", "content": json.dumps(values, ensure_ascii=False)},
        ],
    }
    request = urllib.request.Request(
        f"{config.ARK_BASE_URL}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.ARK_API_KEY}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=config.TRANSLATION_TIMEOUT) as reply:
            payload = json.loads(reply.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        # A TLS handshake to an overseas endpoint drops now and then; one retry
        # clears most of those without tripling the cost of a real outage.
        try:
            with urllib.request.urlopen(request, timeout=config.TRANSLATION_TIMEOUT) as reply:
                payload = json.loads(reply.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as retry_error:
            raise TranslationError(str(retry_error)) from retry_error
        logger.info("Doubao answered on a retry after: %s", error)

    try:
        content = payload["choices"][0]["message"]["content"]
        parsed = json.loads(_strip_code_fence(content))
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise TranslationError(f"unexpected provider response: {error}") from error

    if not isinstance(parsed, dict):
        raise TranslationError("provider returned no JSON object")

    return {
        field: str(parsed[field]).strip()
        for field in values
        if isinstance(parsed.get(field), str) and str(parsed[field]).strip()
    }


def _strip_code_fence(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
        if cleaned.endswith("```"):
            cleaned = cleaned[: -len("```")]
    return cleaned.strip()


def source_hash(values: dict[str, str]) -> str:
    """Stable fingerprint of the source text a translation was made from."""
    payload = json.dumps(values, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def translate_record(obj: object, fields: tuple[str, ...]) -> bool:
    """Fill ``obj.i18n`` with machine translations, keeping manual edits.

    Returns True when the object changed and needs a commit. Nothing happens
    when the integration is disabled or the record has no text yet.
    """
    if not enabled():
        return False

    sources = {
        field: str(getattr(obj, field)).strip()
        for field in fields
        if getattr(obj, field, None) and str(getattr(obj, field)).strip()
    }
    if not sources:
        return False

    digest = source_hash(sources)
    data = dict(getattr(obj, "i18n", None) or {})
    changed = False

    for locale in TARGET_LOCALES:
        entry = dict(data.get(locale) or {})
        automatic = entry.get(PROVIDER_KEY) == PROVIDER_NAME
        missing: dict[str, str] = {}
        for field, text in sources.items():
            current = entry.get(field)
            if current and (not automatic or entry.get(HASH_KEY) == digest):
                continue
            missing[field] = text
        if not missing:
            continue
        try:
            translated = translate_fields(missing, locale)
        except TranslationError as error:
            logger.warning("Doubao translation to %s failed: %s", locale, error)
            continue
        if not translated:
            continue
        entry.update(translated)
        entry[HASH_KEY] = digest
        entry[PROVIDER_KEY] = PROVIDER_NAME
        data[locale] = entry
        changed = True

    if changed:
        setattr(obj, "i18n", data)
    return changed
