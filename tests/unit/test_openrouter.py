import json
import math

import pytest

from src.adapters import openrouter
from src.adapters.openrouter import (
    MissingSettings,
    OpenRouterError,
    OpenRouterSettings,
    load_annotation_settings,
    load_settings,
    openrouter_client,
)
from src.engine.alert_annotation import AnnotationSettings

KEY = "sk-or-secret-key-123"
PROMPT = "SECRET PROMPT TEXT about the filing"
ANNOTATION = AnnotationSettings("openai/gpt-4o-mini", 0.15, 0.60, max_output_tokens=123)
SETTINGS = OpenRouterSettings("https://openrouter.ai/api/v1", KEY, ANNOTATION)
ENV = {
    "LLM_API_KEY": KEY,
    "LLM_MODEL": "openai/gpt-4o-mini",
    "LLM_INPUT_PRICE_PER_MILLION": "0.15",
    "LLM_OUTPUT_PRICE_PER_MILLION": "0.60",
}


def reply(content="hello", *, cost=0.000123, model="openai/gpt-4o-mini-2024-07-18", finish="stop", **message):
    """Shaped like the documented chat completion reply (usage.cost is in US dollars)."""
    usage = {"prompt_tokens": 25, "completion_tokens": 10, "total_tokens": 35}
    if cost is not None:
        usage["cost"] = cost
    return {
        "id": "gen-1",
        "model": model,
        "choices": [{"finish_reason": finish, "index": 0, "message": {"role": "assistant", "content": content, **message}}],
        "usage": usage,
    }


class FakeTransport:
    def __init__(self, status=200, body=None):
        self.status, self.body, self.calls = status, body, []

    def __call__(self, url, headers, payload):
        self.calls.append((url, headers, json.loads(payload)))
        raw = self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode()
        return self.status, raw


def call(body, status=200, settings=SETTINGS):
    transport = FakeTransport(status, body)
    return openrouter_client(settings, transport)(PROMPT), transport


def test_request_has_model_max_tokens_temperature_zero_and_key():
    _, transport = call(reply())
    (url, headers, body), = transport.calls
    assert url == "https://openrouter.ai/api/v1/chat/completions"
    assert headers["Authorization"] == f"Bearer {KEY}"
    assert body["model"] == "openai/gpt-4o-mini"
    assert body["max_tokens"] == 123
    assert body["temperature"] == 0
    assert body["messages"] == [{"role": "user", "content": PROMPT}]


def test_trailing_slash_in_the_url_is_fine():
    transport = FakeTransport(200, reply())
    openrouter_client(OpenRouterSettings("https://example.com/v1/", KEY, ANNOTATION), transport)(PROMPT)
    assert transport.calls[0][0] == "https://example.com/v1/chat/completions"


def test_returns_text_reply_model_and_reported_cost():
    response, _ = call(reply('{"a": 1}'))
    assert response.text == '{"a": 1}'
    assert response.model_id == "openai/gpt-4o-mini-2024-07-18"  # the one the reply names, not the configured one
    assert response.cost_usd == 0.000123


def test_a_cost_of_zero_is_a_real_cost():
    assert call(reply(cost=0))[0].cost_usd == 0.0


@pytest.mark.parametrize("cost", [None, "0.01", -1, True, float("inf")])
def test_a_reply_without_a_usable_cost_is_nan_not_free(cost):
    body = reply(cost=None)
    if cost is not None:
        body["usage"]["cost"] = cost
    assert math.isnan(call(body)[0].cost_usd)


def test_a_reply_without_usage_is_nan():
    body = reply()
    del body["usage"]
    assert math.isnan(call(body)[0].cost_usd)


def test_a_reply_that_names_no_model_uses_the_configured_one():
    body = reply()
    del body["model"]
    assert call(body)[0].model_id == "openai/gpt-4o-mini"


def test_a_refusal_comes_back_as_text_with_its_cost():
    response, _ = call(reply(None, refusal="I can't help with that."))
    assert response.text == "I can't help with that."
    assert response.cost_usd == 0.000123


@pytest.mark.parametrize("finish", ["length", "content_filter"])
def test_a_paid_empty_reply_cut_off_or_filtered_comes_back_as_empty_text(finish):
    response, _ = call(reply("", finish=finish))
    assert (response.text, response.cost_usd) == ("", 0.000123)


def test_a_cut_off_reply_with_text_comes_back_as_text():
    response, _ = call(reply('{"summary": "cut', finish="length"))
    assert response.text == '{"summary": "cut'


def fails(body, status=200, *, match):
    with pytest.raises(OpenRouterError, match=match) as error:
        call(body, status)
    text = f"{error.value} {error.value!r} {error.value.__cause__!r}"
    assert KEY not in text
    assert PROMPT not in text
    return error.value


def test_http_error_raises_one_clear_exception():
    body = {"error": {"code": 401, "message": "No auth credentials found"}}
    fails(body, 401, match=r"HTTP 401.*No auth credentials found")


def test_http_error_with_a_body_that_is_not_json_still_raises_one_exception():
    fails(b"<html>Bad gateway</html>", 502, match="HTTP 502")


def test_error_object_inside_a_200_reply_raises():
    fails({"error": {"code": 429, "message": "Provider returned error"}}, match="Provider returned error")


def test_the_error_message_never_carries_the_key_or_the_prompt():
    leaky = {"error": {"code": 400, "message": f"bad {KEY} and {PROMPT}"}}
    fails(leaky, 400, match="HTTP 400")


@pytest.mark.parametrize(
    "body",
    [
        {"choices": []},
        {"id": "x"},
        reply(None, cost=None),
        reply("", cost=None),
        reply(123, cost=None),
        reply(None, cost=0),
        reply([{"type": "text", "text": "hi"}], cost=None),
        {"choices": ["nope"]},
        [],
    ],
)
def test_a_reply_without_text_raises(body):
    fails(body, match="no text")


# A reply that was paid for but has no usable text is recorded as an empty reply (a Rejection), not lost.


def paid_with_error_object():
    return {**reply(None), "error": {"code": 502, "message": "Provider returned error"}}


def paid_with_choice_error():
    body = reply(None, finish="error")
    body["choices"][0]["error"] = {"code": 502, "message": "upstream failed"}
    return body


@pytest.mark.parametrize(
    "body",
    [
        paid_with_error_object(),
        paid_with_choice_error(),
        reply(None, finish="stop"),  # reasoning only
        reply([{"type": "text", "text": "hi"}]),
        reply(""),
        {"usage": {"cost": 0.000123}},
    ],
)
def test_a_paid_reply_without_usable_text_comes_back_as_empty_text_with_its_cost(body):
    response, _ = call(body)
    assert (response.text, response.cost_usd) == ("", 0.000123)


@pytest.mark.parametrize("cost", [0, None, -1, "0.5"])
def test_an_error_object_in_a_200_reply_without_a_cost_above_zero_still_raises(cost):
    body = paid_with_error_object()
    body["usage"] = {} if cost is None else {"cost": cost}
    fails(body, match="Provider returned error")


# The reply's model id goes into the ledger: nothing in a reply may make a record fail after a paid call.


@pytest.mark.parametrize("model", ["m\x00x", "m\ud800x", 123, {"a": 1}, ["m"], "", "é", "m\nx", "m" * 201, None])
def test_a_model_id_that_is_not_short_printable_ascii_is_replaced_by_the_configured_one(model):
    assert call(reply(model=model))[0].model_id == "openai/gpt-4o-mini"


def test_a_model_id_of_200_printable_ascii_characters_is_kept():
    model = "a/" + "b" * 198
    assert call(reply(model=model))[0].model_id == model


# What the real price can be


def test_the_request_limits_the_provider_price_to_the_configured_prices():
    _, transport = call(reply())
    assert transport.calls[0][2]["provider"] == {"max_price": {"prompt": 0.15, "completion": 0.60}}


def byok(upstream, cost=0.00005, flag=True):
    body = reply(cost=cost)
    body["usage"]["is_byok"] = flag
    body["usage"]["cost_details"] = {} if upstream is None else {"upstream_inference_cost": upstream}
    return body


def test_a_byok_call_adds_the_provider_charge_to_the_cost():
    assert call(byok(0.002))[0].cost_usd == pytest.approx(0.00205)


@pytest.mark.parametrize("upstream", [None, "0.002", -1, True, float("inf")])
def test_a_byok_call_without_a_usable_provider_charge_is_nan(upstream):
    assert math.isnan(call(byok(upstream))[0].cost_usd)


def test_the_provider_charge_is_ignored_when_the_call_is_not_byok():
    assert call(byok(0.002, flag=False))[0].cost_usd == 0.00005
    assert call(byok(None, flag=False))[0].cost_usd == 0.00005


def test_a_200_reply_that_is_not_json_raises():
    fails(b"not json", match="not JSON")


def test_a_network_failure_raises_one_exception():
    def broken(url, headers, payload):
        raise OSError("connection refused")

    with pytest.raises(OpenRouterError, match="could not reach"):
        openrouter_client(SETTINGS, broken)(PROMPT)


def test_only_https_is_accepted():
    with pytest.raises(ValueError, match="https"):
        openrouter_client(OpenRouterSettings("http://openrouter.ai/api/v1", KEY, ANNOTATION), FakeTransport())
    with pytest.raises(ValueError, match="https"):
        load_settings({**ENV, "LLM_URL": "http://openrouter.ai/api/v1"})


@pytest.mark.parametrize("key", ["sk-or-x\nY", "sk-or-x\rY", "sk or x", "sk-or-\tx", "sk-or-é", "sk-or-\x00x", ""])
def test_a_key_with_whitespace_or_unprintable_characters_is_refused_without_repeating_it(key):
    with pytest.raises(ValueError, match="LLM_API_KEY") as error:
        OpenRouterSettings("https://openrouter.ai/api/v1", key, ANNOTATION)  # also when built directly
    assert key.strip() not in str(error.value) or not key.strip()
    with pytest.raises((ValueError, MissingSettings)) as error:
        load_settings({**ENV, "LLM_API_KEY": key})
    assert key not in str(error.value) or not key


def test_the_key_is_not_in_the_settings_repr():
    assert KEY not in repr(SETTINGS)


def test_the_real_transport_sends_one_request_and_does_not_follow_a_redirect(monkeypatch):
    seen = []

    class Connection:
        def __init__(self, host, port=None, timeout=None):
            seen.append(("connect", host, port))

        def request(self, method, path, body, headers):
            seen.append((method, path))

        def getresponse(self):
            class Response:
                status = 302
                def read(self, amount=None):
                    return b""

            return Response()

        def close(self):
            pass

    monkeypatch.setattr(openrouter.http.client, "HTTPSConnection", Connection)
    with pytest.raises(OpenRouterError, match="HTTP 302"):
        openrouter_client(SETTINGS)(PROMPT)
    assert seen == [("connect", "openrouter.ai", None), ("POST", "/api/v1/chat/completions")]


# Settings from the environment


def test_settings_from_the_environment():
    settings = load_settings(ENV)
    assert settings.url == "https://openrouter.ai/api/v1"  # the default
    assert settings.api_key == KEY
    assert settings.annotation == AnnotationSettings("openai/gpt-4o-mini", 0.15, 0.60)


def test_a_url_and_a_budget_cap_can_be_given():
    settings = load_settings({**ENV, "LLM_URL": "https://example.com/v1"}, budget_cap_usd=0.01)
    assert settings.url == "https://example.com/v1"
    assert settings.annotation.budget_cap_usd == 0.01


def test_one_message_names_every_missing_variable():
    with pytest.raises(MissingSettings) as error:
        load_settings({})
    message = str(error.value)
    for name in ENV:
        assert name in message
    assert "LLM_URL" not in message  # it has a default


@pytest.mark.parametrize("placeholder", ["", "  ", "ai_key"])
def test_empty_and_placeholder_values_count_as_missing(placeholder):
    with pytest.raises(MissingSettings, match="LLM_API_KEY") as error:
        load_settings({**ENV, "LLM_API_KEY": placeholder})
    assert "LLM_MODEL" not in str(error.value)


@pytest.mark.parametrize("url", ["", "URL"])
def test_an_empty_or_placeholder_url_means_the_default(url):
    assert load_settings({**ENV, "LLM_URL": url}).url == "https://openrouter.ai/api/v1"


def test_a_price_that_is_not_a_number_names_its_variable():
    with pytest.raises(ValueError, match="LLM_INPUT_PRICE_PER_MILLION"):
        load_settings({**ENV, "LLM_INPUT_PRICE_PER_MILLION": "cheap"})


def test_the_model_and_the_prices_load_without_a_key():
    env = {name: value for name, value in ENV.items() if name != "LLM_API_KEY"}
    assert load_annotation_settings(env) == AnnotationSettings("openai/gpt-4o-mini", 0.15, 0.60)
    assert load_annotation_settings(env, budget_cap_usd=0.01).budget_cap_usd == 0.01


def test_the_free_settings_still_name_every_missing_model_and_price_but_not_the_key():
    with pytest.raises(MissingSettings) as error:
        load_annotation_settings({})
    message = str(error.value)
    assert all(name in message for name in ENV if name != "LLM_API_KEY") and "LLM_API_KEY" not in message
