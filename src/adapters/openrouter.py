"""The production LlmClient (the port in src/engine/alert_annotation.py): OpenRouter chat completions.

Standard library only. The cost of a call comes from `usage.cost` in the reply, in US dollars; the reply always
carries `usage` (https://openrouter.ai/docs/cookbook/administration/usage-accounting). Errors have the shape
`{"error": {"code", "message"}}`, as an HTTP error status or inside a 200 reply
(https://openrouter.ai/docs/api_reference/errors-and-debugging).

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

    def __post_init__(self):
        # Checked here so settings built by hand are as safe as loaded ones; neither message repeats the key.
        if urlsplit(self.url).scheme != "https":
            raise ValueError("LLM_URL must be an https URL")
        key = self.api_key
        if not key or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
            raise ValueError("LLM_API_KEY must be printable ASCII without spaces or line breaks")


def _load(env: Mapping[str, str] | None, required: tuple[str, ...], annotation_overrides: dict):
    """The reader of the variables and the annotation settings, once every name in `required` is filled in."""
    env = os.environ if env is None else env

    def value(name: str) -> str:
        text = env.get(name, "").strip()
        return "" if text in _PLACEHOLDERS else text

    missing = [name for name in required if not value(name)]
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
    return value, replace(annotation, **annotation_overrides)


def load_annotation_settings(env: Mapping[str, str] | None = None, **annotation_overrides) -> AnnotationSettings:
    """LLM_MODEL and the two LLM_*_PRICE_PER_MILLION variables, without the key: what an estimate needs (the free run of `annotate`)."""
    return _load(env, _REQUIRED[1:], annotation_overrides)[1]


def load_settings(env: Mapping[str, str] | None = None, **annotation_overrides) -> OpenRouterSettings:
    """Read LLM_URL (optional), LLM_API_KEY, LLM_MODEL and the two LLM_*_PRICE_PER_MILLION variables."""
    value, annotation = _load(env, _REQUIRED, annotation_overrides)
    return OpenRouterSettings(value("LLM_URL") or DEFAULT_URL, value("LLM_API_KEY"), annotation)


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


def _amount(value) -> float | None:
    """A finite number of 0 or more, else None."""
    ok = isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
    return float(value) if ok else None


def _cost(usage) -> float:
    """usage.cost in US dollars; NaN when it is not usable, so a reply is never counted as free."""
    usage = usage if isinstance(usage, dict) else {}
    cost = _amount(usage.get("cost"))
    if usage.get("is_byok") is True:
        # The provider bills the key's owner directly. The documentation does not say whether usage.cost already
        # includes that charge, so it is added: counting too much is the safe side of a budget.
        details = usage.get("cost_details")
        upstream = _amount(details.get("upstream_inference_cost")) if isinstance(details, dict) else None
        cost = None if cost is None or upstream is None else cost + upstream
    return math.nan if cost is None else cost


def _model(reply_model, configured: str) -> str:
    # The reply's model id is stored in the ledger: a NUL, a lone surrogate or a non-string must not make a
    # record fail after the call was paid.
    ok = isinstance(reply_model, str) and 0 < len(reply_model) <= 200 and reply_model.isascii() and reply_model.isprintable()
    return reply_model if ok else configured


def openrouter_client(settings: OpenRouterSettings, transport: Transport = _post) -> LlmClient:
    """An LlmClient for `settings`: one POST per prompt, model and max_tokens from the annotation settings."""
    url = settings.url.rstrip("/") + "/chat/completions"
    annotation, key = settings.annotation, settings.api_key
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    def client(prompt: str) -> LlmResponse:
        body = json.dumps(
            {
                "model": annotation.model_id,
                "max_tokens": annotation.max_output_tokens,
                "temperature": 0,
                # OpenRouter refuses the call when no provider is within these prices (US dollars per million tokens).
                "provider": {
                    "max_price": {
                        "prompt": annotation.input_price_per_million,
                        "completion": annotation.output_price_per_million,
                    }
                },
                "messages": [{"role": "user", "content": prompt}],
            }
        ).encode()

        def detail(error) -> str:
            # Neither the key nor the prompt may leave through a provider's error text.
            message = error.get("message") if isinstance(error, dict) else None
            text = str(message or "no error message").replace(key, "***")
            return (text.replace(prompt, "***") if prompt else text)[:200]

        try:
            status, raw = transport(url, headers, body)
        except (OSError, http.client.HTTPException):
            raise OpenRouterError("OpenRouter: could not reach the server") from None
        parsed = _json(raw)
        data = parsed if isinstance(parsed, dict) else {}
        error = data.get("error") if isinstance(data.get("error"), dict) else None
        if status != 200:
            raise OpenRouterError(f"OpenRouter: HTTP {status}: {detail(error)}")
        if parsed is None:
            raise OpenRouterError("OpenRouter: the reply is not JSON")
        choices = data.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
        message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
        cost = _cost(data.get("usage"))
        text = None if error else message.get("content") or message.get("refusal")  # a refusal is paid for too
        if not isinstance(text, str) or not text:
            # A paid reply without text becomes an empty reply, which the engine records as a Rejection.
            cut_off = choice.get("finish_reason") in ("length", "content_filter") and not error
            if not (cost > 0 or cut_off):
                reason = detail(error or choice.get("error")) if error or choice.get("error") else None
                raise OpenRouterError(f"OpenRouter: the reply has no text{f': {reason}' if reason else ''}")
            text = ""
        return LlmResponse(text, _model(data.get("model"), annotation.model_id), cost)

    return client
