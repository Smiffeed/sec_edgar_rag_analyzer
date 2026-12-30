"""The production LlmClient (the port in src/engine/alert_annotation.py): OpenRouter chat completions.

Standard library only. The cost of a call comes from `usage.cost` in the reply, in US dollars; the reply always
carries `usage` (https://openrouter.ai/docs/guides/guides/usage-accounting). Errors have the shape
`{"error": {"code", "message"}}`, as an HTTP error status or inside a 200 reply
(https://openrouter.ai/docs/api-reference/errors-and-debugging).

No retry: a rerun pays only for what the ledger does not hold. The key and the prompt never go into an
exception or a repr.
"""

import http.client
import json
import math
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit

from src.engine.alert_annotation import AnnotationSettings, LlmClient, LlmResponse

DEFAULT_URL = "https://openrouter.ai/api/v1"
# .env.example values that mean "not filled in".
_PLACEHOLDERS = {"URL", "ai_key"}
_REQUIRED = ("LLM_API_KEY", "LLM_MODEL", "LLM_INPUT_PRICE_PER_MILLION", "LLM_OUTPUT_PRICE_PER_MILLION")
_TIMEOUT_SECONDS = 120
_MAX_REPLY_BYTES = 4_000_000

# (url, headers, body) -> (HTTP status, body): the one seam the tests replace.
Transport = Callable[[str, dict[str, str], bytes], tuple[int, bytes]]


class MissingSettings(ValueError):
    """One or more required environment variables are empty or still the .env.example placeholder."""


class OpenRouterError(Exception):
    """The call failed or came back unusable. The message names neither the key nor the prompt."""


@dataclass(frozen=True)
class OpenRouterSettings:
    url: str  # base URL, https only; "/chat/completions" is added
    api_key: str = field(repr=False)
    annotation: AnnotationSettings


def _https(url: str) -> str:
    if urlsplit(url).scheme != "https":
        raise ValueError("LLM_URL must be an https URL")
    return url


def load_settings(env: Mapping[str, str] | None = None, **annotation_overrides) -> OpenRouterSettings:
    """Read LLM_URL (optional), LLM_API_KEY, LLM_MODEL and the two LLM_*_PRICE_PER_MILLION variables."""
    env = os.environ if env is None else env

    def value(name: str) -> str:
        text = env.get(name, "").strip()
        return "" if text in _PLACEHOLDERS else text

    missing = [name for name in _REQUIRED if not value(name)]
    if missing:
        raise MissingSettings(f"Missing environment variables: {', '.join(missing)}. See .env.example.")

    def price(name: str) -> float:
        try:
            return float(value(name))
        except ValueError:
            raise ValueError(f"{name} must be a number (US dollars per million tokens)") from None

    annotation = AnnotationSettings(
        value("LLM_MODEL"), price("LLM_INPUT_PRICE_PER_MILLION"), price("LLM_OUTPUT_PRICE_PER_MILLION")
    )
    return OpenRouterSettings(_https(value("LLM_URL") or DEFAULT_URL), value("LLM_API_KEY"), replace(annotation, **annotation_overrides))


def _post(url: str, headers: dict[str, str], body: bytes) -> tuple[int, bytes]:
    # http.client follows no redirects: a 3xx comes back as a status and is treated as an error.
    parts = urlsplit(url)
    connection = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=_TIMEOUT_SECONDS)
    try:
        connection.request("POST", parts.path, body, headers)
        response = connection.getresponse()
        return response.status, response.read(_MAX_REPLY_BYTES)
    finally:
        connection.close()


def _json(raw: bytes):
    try:
        return json.loads(raw)
    except ValueError:  # includes bad UTF-8
        return None


def openrouter_client(settings: OpenRouterSettings, transport: Transport = _post) -> LlmClient:
    """An LlmClient for `settings`: one POST per prompt, model and max_tokens from the annotation settings."""
    url = _https(settings.url).rstrip("/") + "/chat/completions"
    annotation, key = settings.annotation, settings.api_key
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    def client(prompt: str) -> LlmResponse:
        body = json.dumps(
            {
                "model": annotation.model_id,
                "max_tokens": annotation.max_output_tokens,
                "temperature": 0,
                "messages": [{"role": "user", "content": prompt}],
            }
        ).encode()
        try:
            status, raw = transport(url, headers, body)
        except (OSError, http.client.HTTPException):
            raise OpenRouterError("OpenRouter: could not reach the server") from None
        data = _json(raw)
        error = data.get("error") if isinstance(data, dict) else None
        if isinstance(error, dict) or status != 200:
            message = error.get("message") if isinstance(error, dict) else None
            # Neither the key nor the prompt may leave through a provider's error text.
            detail = str(message or "no error message").replace(key, "***")
            detail = (detail.replace(prompt, "***") if prompt else detail)[:200]
            raise OpenRouterError(f"OpenRouter: HTTP {status}: {detail}")
        if data is None:
            raise OpenRouterError("OpenRouter: the reply is not JSON")
        data = data if isinstance(data, dict) else {}
        choices = data.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices else None
        message = choice.get("message") if isinstance(choice, dict) else None
        message = message if isinstance(message, dict) else {}
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        # A reply without a usable cost must not count as free: NaN makes annotate_alerts use its estimate.
        cost = usage.get("cost")
        usable = isinstance(cost, int | float) and not isinstance(cost, bool) and math.isfinite(cost) and cost >= 0
        cost = float(cost) if usable else math.nan
        text = message.get("content") or message.get("refusal")  # a refusal is paid for: it becomes a Rejection
        if not isinstance(text, str) or not text:
            finish = choice.get("finish_reason") if isinstance(choice, dict) else None
            if finish not in ("length", "content_filter") or message.get("content") not in (None, ""):
                raise OpenRouterError("OpenRouter: the reply has no text")
            text = ""  # cut off or filtered before any text, but paid for
        return LlmResponse(text, data.get("model") or annotation.model_id, cost)

    return client
