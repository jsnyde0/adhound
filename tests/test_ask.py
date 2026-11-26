"""ask with fake backends: httpx.MockTransport for the endpoint, a tiny Python script for the command."""

import base64
import email.utils
import json
import math
import subprocess
import sys
import time

import httpx
import pytest

from adhound import asking
from adhound import (
    AskError,
    Attempt,
    BadReply,
    Command,
    Endpoint,
    Misfit,
    RateLimited,
    Retry,
    StatusError,
    TransportError,
    ask,
)

SCHEMA = {
    "title": "Pick",
    "type": "object",
    "properties": {"color": {"type": "string", "enum": ["red", "blue"]}, "n": {"type": "integer"}},
    "required": ["color", "n"],
    "additionalProperties": False,
}
GOOD = {"color": "red", "n": 3}
POLICY = Retry(retries=2, transport_waits=(2, 4), rate_limit_pause=5, rate_limit_max_wait=10)


def completion(content, model="m-reported", usage=None, refusal=None):
    message = {"role": "assistant", "content": content}
    if refusal is not None:
        message["refusal"] = refusal
    body = {"model": model, "choices": [{"message": message}]}
    if usage is not None:
        body["usage"] = usage
    return httpx.Response(200, json=body)


def ok(answer=GOOD, **kw):
    return completion(json.dumps(answer), **kw)


class Script:
    """A fake endpoint: each request takes the next scripted step (a Response, an exception, or a callable)."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.requests: list[httpx.Request] = []

    def __call__(self, request):
        self.requests.append(request)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step(request) if callable(step) else step

    def backend(self, **kw):
        return Endpoint(base_url="https://router.test/v1", model="m-asked", api_key="k", transport=httpx.MockTransport(self), **kw)


@pytest.fixture
def slept(monkeypatch):
    waits: list[float] = []
    monkeypatch.setattr(asking, "_sleep", waits.append)
    return waits


def call(script, retry=POLICY, **kw):
    attempts: list[Attempt] = []
    try:
        result = ask("Pick one.", SCHEMA, backend=script.backend(), retry=retry, on_attempt=attempts.append, **kw)
    except AskError as e:
        return e, attempts
    return result, attempts


def connect_error():
    return httpx.ConnectError("refused")


def limited(retry_after=None):
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    return httpx.Response(429, headers=headers, text="slow down")


# --- the request and the return shape ---


def test_success_returns_the_five_fields_and_sends_a_strict_schema(slept):
    script = Script(ok(usage={"total_tokens": 9}))
    result, attempts = call(script)
    assert result["answer"] == GOOD and json.loads(result["raw"]) == GOOD
    assert result["usage"] == {"total_tokens": 9} and result["model"] == "m-reported"
    assert isinstance(result["seconds"], float) and result["seconds"] >= 0
    request = script.requests[0]
    assert str(request.url) == "https://router.test/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer k"
    body = json.loads(request.content)
    assert body["model"] == "m-asked"
    assert body["messages"] == [{"role": "user", "content": "Pick one."}]
    fmt = body["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["name"] == "Pick" and fmt["json_schema"]["strict"] is True
    assert "title" not in fmt["json_schema"]["schema"]
    assert [(a.number, a.outcome, a.error, a.wait) for a in attempts] == [(1, "ok", None, None)]
    assert slept == []


def test_usage_missing_is_empty_and_model_falls_back_to_the_configured_one():
    script = Script(httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(GOOD)}}]}))
    result, _ = call(script)
    assert result["usage"] == {} and result["model"] == "m-asked"


def test_key_is_read_from_the_named_environment_variable(monkeypatch):
    monkeypatch.setenv("TOY_KEY", "from-env")
    script = Script(ok())
    backend = Endpoint(base_url="https://router.test/v1", model="m", api_key_env="TOY_KEY", transport=httpx.MockTransport(script))
    ask("p", SCHEMA, backend=backend)
    assert script.requests[0].headers["authorization"] == "Bearer from-env"


def test_images_go_as_a_list_of_parts_url_strings_as_they_are_bytes_as_data_urls():
    png = b"\x89PNG\r\n\x1a\n" + b"rest"
    script = Script(ok())
    ask("p", SCHEMA, backend=script.backend(), images=["https://img.test/1.jpg", png])
    content = json.loads(script.requests[0].content)["messages"][0]["content"]
    assert content == [
        {"type": "text", "text": "p"},
        {"type": "image_url", "image_url": {"url": "https://img.test/1.jpg"}},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
    ]


@pytest.mark.parametrize(
    "head, kind",
    [(b"\xff\xd8\xff\xe0", "jpeg"), (b"\x89PNG\r\n\x1a\n", "png"), (b"RIFF\0\0\0\0WEBP", "webp"), (b"GIF89a", "gif"), (b"GIF87a", "gif")],
)
def test_image_bytes_are_typed_by_their_first_bytes(head, kind):
    script = Script(ok())
    ask("p", SCHEMA, backend=script.backend(), images=[head + b"x"])
    url = json.loads(script.requests[0].content)["messages"][0]["content"][1]["image_url"]["url"]
    assert url.startswith(f"data:image/{kind};base64,")


# --- arguments that are wrong: ValueError before any request ---


@pytest.mark.parametrize(
    "kwargs, match",
    [
        ({"images": [b"not an image"]}, "image"),
        ({"retry": Retry(retries=1, transport_waits=())}, "transport_waits"),
    ],
)
def test_wrong_arguments_raise_value_error_before_any_request(kwargs, match):
    script = Script()
    attempts = []
    with pytest.raises(ValueError, match=match):
        ask("p", SCHEMA, backend=script.backend(), on_attempt=attempts.append, **kwargs)
    assert script.requests == [] and attempts == []


@pytest.mark.parametrize(
    "key_fields",
    [{}, {"api_key": ""}, {"api_key": "a", "api_key_env": "TOY_KEY"}, {"api_key_env": "TOY_UNSET_KEY"}, {"api_key_env": "TOY_EMPTY_KEY"}],
)
def test_missing_empty_or_doubled_key_raises_value_error(monkeypatch, key_fields):
    monkeypatch.delenv("TOY_UNSET_KEY", raising=False)
    monkeypatch.setenv("TOY_EMPTY_KEY", "")
    script = Script()
    backend = Endpoint(base_url="https://router.test/v1", model="m", transport=httpx.MockTransport(script), **key_fields)
    with pytest.raises(ValueError, match="key"):
        ask("p", SCHEMA, backend=backend)
    assert script.requests == []


def test_the_key_value_never_appears_in_an_error_message(monkeypatch):
    monkeypatch.setenv("TOY_KEY", "sekrit-value")
    script = Script(httpx.Response(401, text="bad key"))
    backend = Endpoint(base_url="https://router.test/v1", model="m", api_key_env="TOY_KEY", transport=httpx.MockTransport(script))
    with pytest.raises(StatusError) as e:
        ask("p", SCHEMA, backend=backend)
    assert "sekrit-value" not in str(e.value) and "sekrit-value" not in repr(e.value.__dict__)


# --- the retry loop (Contract 2.2) ---


def test_default_policy_is_no_retries(slept):
    script = Script(connect_error(), ok())
    attempts = []
    with pytest.raises(TransportError):
        ask("p", SCHEMA, backend=script.backend(), on_attempt=attempts.append)
    assert len(script.requests) == 1 and slept == [] and [a.wait for a in attempts] == [None]


def test_transport_errors_wait_by_position_then_succeed(slept):
    result, attempts = call(Script(connect_error(), httpx.ReadTimeout("slow"), ok()))
    assert result["answer"] == GOOD
    assert slept == [2, 4]
    assert [(a.number, a.outcome, a.wait) for a in attempts] == [(1, "transport", 2), (2, "transport", 4), (3, "ok", None)]
    assert all(isinstance(a.error, TransportError) for a in attempts[:2])


def test_transport_wait_is_by_attempt_position_even_after_a_rate_limit(slept):
    result, _ = call(Script(limited("1"), connect_error(), ok()))
    assert result["answer"] == GOOD and slept == [1.0, 4]


def test_retries_spent_raises_the_last_error_unslept(slept):
    error, attempts = call(Script(connect_error(), connect_error(), connect_error()))
    assert isinstance(error, TransportError)
    assert slept == [2, 4] and [a.wait for a in attempts] == [2, 4, None]


def test_one_budget_is_shared_by_transport_errors_and_rate_limits(slept):
    error, attempts = call(Script(limited(), connect_error(), limited()))
    assert isinstance(error, RateLimited) and len(attempts) == 3
    assert slept == [5, 4] and [a.outcome for a in attempts] == ["rate_limited", "transport", "rate_limited"]


def test_rate_limit_waits_retry_after_seconds(slept):
    result, attempts = call(Script(limited("3.5"), ok()))
    assert result["answer"] == GOOD and slept == [3.5]
    assert attempts[0].outcome == "rate_limited" and attempts[0].error.retry_after == 3.5 and attempts[0].error.body == "slow down"


def test_rate_limit_without_retry_after_waits_the_pause(slept):
    result, _ = call(Script(limited(), ok()))
    assert result["answer"] == GOOD and slept == [5]


def test_rate_limit_retry_after_http_date_waits_until_then(slept):
    when = email.utils.formatdate(time.time() + 8, usegmt=True)
    result, _ = call(Script(limited(when), ok()))
    assert result["answer"] == GOOD and len(slept) == 1 and 5 < slept[0] <= 8


def test_rate_limit_retry_after_date_in_the_past_waits_zero(slept):
    when = email.utils.formatdate(time.time() - 100, usegmt=True)
    call(Script(limited(when), ok()))
    assert slept == [0.0]


@pytest.mark.parametrize("header", ["-1", "-inf", "Wed, 21 Oct 2015 07:28:00 -0000", "soon", ""])
def test_unusable_retry_after_falls_back_to_the_pause(slept, header):
    result, attempts = call(Script(limited(header), ok()))
    assert result["answer"] == GOOD and slept == [5] and attempts[0].error.retry_after is None


@pytest.mark.parametrize("header", ["inf", "nan"])
def test_infinite_retry_after_fails_at_once(slept, header):
    error, attempts = call(Script(limited(header), ok()), retry=Retry(retries=2, transport_waits=(2, 4), rate_limit_pause=5))
    assert isinstance(error, RateLimited) and error.retry_after == math.inf
    assert slept == [] and [a.wait for a in attempts] == [None]


def test_rate_limit_above_the_wait_cap_fails_at_once_unslept(slept):
    error, attempts = call(Script(limited("20"), ok()))
    assert isinstance(error, RateLimited) and slept == [] and [a.wait for a in attempts] == [None]


def test_pause_above_the_wait_cap_fails_at_once(slept):
    error, _ = call(Script(limited(), ok()), retry=Retry(retries=1, transport_waits=(1,), rate_limit_pause=30, rate_limit_max_wait=10))
    assert isinstance(error, RateLimited) and slept == []


def test_no_cap_waits_any_finite_retry_after(slept):
    result, _ = call(Script(limited("600"), ok()), retry=Retry(retries=1, transport_waits=(1,), rate_limit_pause=5))
    assert result["answer"] == GOOD and slept == [600.0]


def test_rate_limit_is_never_retried_when_pause_is_none(slept):
    error, attempts = call(Script(limited("1"), ok()), retry=Retry(retries=2, transport_waits=(2, 4)))
    assert isinstance(error, RateLimited) and slept == [] and len(attempts) == 1


@pytest.mark.parametrize("status", [400, 401, 404, 500, 502, 503])
def test_other_statuses_are_never_retried(slept, status):
    error, attempts = call(Script(httpx.Response(status, text="nope"), ok()))
    assert isinstance(error, StatusError) and error.status == status and error.body == "nope"
    assert slept == [] and [(a.outcome, a.wait) for a in attempts] == [("status", None)]


@pytest.mark.parametrize("status", [300, 302, 304])
def test_a_redirect_that_cannot_be_followed_is_a_status_error(status):
    error, _ = call(Script(httpx.Response(status)))
    assert isinstance(error, StatusError) and error.status == status


def test_redirects_are_followed():
    script = Script(httpx.Response(307, headers={"Location": "https://router.test/v2/chat/completions"}), ok())
    result, _ = call(script)
    assert result["answer"] == GOOD and str(script.requests[1].url).endswith("/v2/chat/completions")


NO_WAIT = Retry(retries=2, transport_waits=(0, 0))


def redirect_loop():
    return httpx.Response(307, headers={"Location": "https://router.test/v1/chat/completions"})


def undecodable():
    return httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(b"not gzip at all"))


@pytest.mark.parametrize(
    "steps, cls",
    [
        ([httpx.DecodingError("d")] * 3 + [ok()], "DecodingError"),
        ([httpx.TooManyRedirects("r")] * 3 + [ok()], "TooManyRedirects"),
        ([undecodable()] * 3 + [ok()], "DecodingError"),
        ([redirect_loop()] * 70, "TooManyRedirects"),
    ],
    ids=["decoding-raised", "redirects-raised", "decoding-real", "redirects-real"],
)
def test_decoding_errors_and_too_many_redirects_are_bad_replies_never_retried(slept, steps, cls):
    # Contract 2.4, open point 5.9 ruled 2026-11-25: data-integrity failures, not transport errors.
    error, attempts = call(Script(*steps), retry=NO_WAIT)
    assert isinstance(error, BadReply) and not isinstance(error, TransportError)
    assert str(error).startswith(f"the model endpoint sent a reply ask cannot use: {cls}: ")
    assert [(a.number, a.outcome, a.error, a.wait) for a in attempts] == [(1, "bad_reply", error, None)]
    assert slept == [] and error.__cause__ is None and error.__context__ is None


@pytest.mark.parametrize("exc", [httpx.ConnectTimeout("t"), httpx.PoolTimeout("t")])
def test_connect_and_pool_timeouts_are_retried(slept, exc):
    error, attempts = call(Script(exc, exc, exc, ok()), retry=NO_WAIT)
    assert isinstance(error, TransportError)
    assert [(a.outcome, a.wait) for a in attempts] == [("transport", 0), ("transport", 0), ("transport", None)]


@pytest.mark.parametrize(
    "exc", [httpx.ConnectTimeout("t"), httpx.PoolTimeout("t"), httpx.WriteTimeout("t"), httpx.RemoteProtocolError("r")]
)
def test_every_other_httpx_error_while_sending_is_a_transport_error(exc):
    error, _ = call(Script(exc), retry=Retry())
    assert isinstance(error, TransportError)


def test_a_defect_inside_send_propagates_as_itself():
    with pytest.raises(ZeroDivisionError):
        call(Script(ZeroDivisionError("bug")))


# --- misfits (never retried) ---


@pytest.mark.parametrize(
    "response, reason",
    [
        (completion("not json"), "not JSON"),
        (completion(""), "empty"),
        (completion(None), "empty"),
        (completion(json.dumps(GOOD), refusal="I will not"), "refus"),
        (completion(json.dumps({"color": "green", "n": 1})), "color"),
        (completion(json.dumps({"color": "red"})), 'missing "n"'),
        (completion(json.dumps({"color": "red", "n": 1, "x": 2})), '"x"'),
        (completion(json.dumps([1])), "object"),
        (httpx.Response(200, text="<html>"), "chat completion"),
        (httpx.Response(204), "chat completion"),
        (httpx.Response(200, json={"choices": []}), "chat completion"),
    ],
)
def test_misfits_raise_at_once_and_are_never_retried(slept, response, reason):
    error, attempts = call(Script(response, ok()))
    assert isinstance(error, Misfit) and reason in error.reason
    assert str(error).startswith("the model's reply did not fit Pick: ")
    assert slept == [] and [(a.outcome, a.wait) for a in attempts] == [("misfit", None)]


def test_misfit_names_the_path_and_key():
    schema = {
        "title": "CollectedEvents",
        "type": "object",
        "properties": {
            "events": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"name": {"type": "string"}, "confidence": {"type": "number"}},
                    "required": ["name", "confidence"],
                },
            }
        },
        "required": ["events"],
    }
    reply = {"events": [{"name": "a", "confidence": 1}, {"name": "b"}]}
    script = Script(completion(json.dumps(reply)))
    with pytest.raises(Misfit, match=r'did not fit CollectedEvents.*events\[1\]: missing "confidence"') as e:
        ask("p", schema, backend=script.backend())
    assert e.value.raw == json.dumps(reply)


def test_schema_without_title_is_named_the_schema():
    untitled = {k: v for k, v in SCHEMA.items() if k != "title"}
    script = Script(completion("nope"))
    with pytest.raises(Misfit, match="did not fit the schema: "):
        ask("p", untitled, backend=script.backend())
    assert json.loads(script.requests[0].content)["response_format"]["json_schema"]["name"] == "answer"


# --- the strict subset checker and the normaliser ---

DEFS_SCHEMA = {
    "title": "Doc",
    "type": "object",
    "$defs": {"Tag": {"type": "object", "properties": {"k": {"const": "x"}}, "required": ["k"]}},
    "properties": {
        "tags": {"type": "array", "items": {"$ref": "#/$defs/Tag"}},
        "when": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "ratio": {"type": "number"},
        "flag": {"type": "boolean"},
    },
    "required": ["tags", "when", "ratio", "flag"],
}


@pytest.mark.parametrize(
    "answer, reason",
    [
        ({"tags": [{"k": "x"}], "when": None, "ratio": 1, "flag": True}, None),
        ({"tags": [{"k": "x"}], "when": "today", "ratio": 0.5, "flag": False}, None),
        ({"tags": [{"k": "y"}], "when": None, "ratio": 1, "flag": True}, "tags[0].k"),
        ({"tags": [{"k": "x"}], "when": 3, "ratio": 1, "flag": True}, "when"),
        ({"tags": [{"k": "x"}], "when": None, "ratio": "1", "flag": True}, "ratio"),
        ({"tags": [{"k": "x"}], "when": None, "ratio": True, "flag": True}, "ratio"),
        ({"tags": {}, "when": None, "ratio": 1, "flag": True}, "tags"),
        ({"tags": [], "when": None, "ratio": 1, "flag": 1}, "flag"),
    ],
)
def test_checker_covers_ref_defs_anyof_const_items_and_types(answer, reason):
    script = Script(completion(json.dumps(answer)))
    if reason is None:
        assert ask("p", DEFS_SCHEMA, backend=script.backend())["answer"] == answer
    else:
        with pytest.raises(Misfit) as e:
            ask("p", DEFS_SCHEMA, backend=script.backend())
        assert e.value.reason.startswith(reason)


def test_integer_rejects_a_fraction_and_accepts_a_whole_float():
    for n, fits in ((2.5, False), (2.0, True)):
        script = Script(completion(json.dumps({"color": "red", "n": n})))
        if fits:
            ask("p", SCHEMA, backend=script.backend())
        else:
            with pytest.raises(Misfit):
                ask("p", SCHEMA, backend=script.backend())


def test_normaliser_makes_every_object_strict_and_moves_refused_keywords_into_description():
    schema = {
        "title": "Root",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "$defs": {"Leaf": {"title": "Leaf", "type": "object", "properties": {"v": {"type": "string", "default": "a"}}}},
        "properties": {
            "name": {"type": "string", "minLength": 2, "maxLength": 9, "description": "a name"},
            "mail": {"type": "string", "format": "email"},
            "code": {"type": "string", "format": "iban", "pattern": "(?=x)x"},
            "plain": {"type": "string", "pattern": "^[a-z]+$"},
            "leaf": {"$ref": "#/$defs/Leaf", "description": "one leaf"},
            "either": {"oneOf": [{"type": "string"}, {"type": "integer"}]},
            "empty": {"type": "object"},
        },
        "required": ["name"],
    }
    script = Script(ok())
    try:
        ask("p", schema, backend=script.backend())
    except Misfit:
        pass
    sent = json.loads(script.requests[0].content)["response_format"]["json_schema"]["schema"]
    assert "title" not in sent and "$schema" not in sent
    assert sent["additionalProperties"] is False
    assert sent["required"] == ["name", "mail", "code", "plain", "leaf", "either", "empty"]
    assert sent["properties"]["name"] == {"type": "string", "description": "a name minLength=2 maxLength=9"}
    assert sent["properties"]["mail"] == {"type": "string", "format": "email"}
    assert sent["properties"]["code"] == {"type": "string", "description": "format=iban pattern=(?=x)x"}
    assert sent["properties"]["plain"] == {"type": "string", "pattern": "^[a-z]+$"}
    assert sent["properties"]["leaf"] == {"anyOf": [{"$ref": "#/$defs/Leaf"}], "description": "one leaf"}
    assert sent["properties"]["either"] == {"anyOf": [{"type": "string"}, {"type": "integer"}]}
    assert sent["properties"]["empty"] == {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
    leaf = sent["$defs"]["Leaf"]
    assert leaf == {"type": "object", "properties": {"v": {"type": "string"}}, "required": ["v"], "additionalProperties": False}
    assert schema["properties"]["name"]["minLength"] == 2, "the caller's schema is not changed"


# --- the command backend ---

ENVELOPE = """
import json, sys
prompt = sys.stdin.read()
print(json.dumps({"type": "result", "is_error": False, "result": "ignored when structured_output is there",
                  "structured_output": {"color": "blue", "n": len(sys.argv)},
                  "usage": {"input_tokens": 3}, "modelUsage": {"toy-model-1": {}}}))
"""


def command(script, *extra):
    return Command(argv=(sys.executable, "-c", script, *extra))


def test_command_backend_returns_the_same_shape():
    result = ask("p", SCHEMA, backend=command(ENVELOPE))
    assert result["answer"] == {"color": "blue", "n": 1}
    assert json.loads(result["raw"]) == result["answer"]
    assert result["usage"] == {"input_tokens": 3} and result["model"] == "toy-model-1"
    assert isinstance(result["seconds"], float)


def test_command_reads_the_prompt_on_stdin_with_the_schema_and_fills_the_schema_placeholder(tmp_path):
    seen = tmp_path / "seen.json"
    echo = f"""
import json, sys
open({str(seen)!r}, "w").write(json.dumps({{"stdin": sys.stdin.read(), "argv": sys.argv[1:]}}))
print(json.dumps({{"color": "red", "n": 1}}))
"""
    result = ask("Pick one.", SCHEMA, backend=command(echo, "--json-schema", "{schema}"))
    assert result["answer"] == {"color": "red", "n": 1} and result["usage"] == {} and result["model"] == sys.executable
    got = json.loads(seen.read_text())
    assert got["stdin"].startswith("Pick one.\n") and '"additionalProperties": false' in got["stdin"]
    sent = json.loads(got["argv"][1])
    assert got["argv"][0] == "--json-schema" and sent["required"] == ["color", "n"] and "title" not in sent


def test_command_envelope_result_text_is_used_without_structured_output():
    script = 'import json; print(json.dumps({"type": "result", "is_error": False, "result": json.dumps({"color": "red", "n": 2})}))'
    assert ask("p", SCHEMA, backend=command(script))["answer"] == {"color": "red", "n": 2}


@pytest.mark.parametrize(
    "script, reason",
    [
        ('print("hello")', "not JSON"),
        ('import json; print(json.dumps({"color": "pink", "n": 1}))', "color"),
        ('import json; print(json.dumps({"type": "result", "is_error": False, "result": "sure! here"}))', "not JSON"),
        ('import json; print(json.dumps({"type": "result", "is_error": False, "result": ""}))', "empty"),
    ],
)
def test_command_misfits_are_never_retried(slept, script, reason):
    attempts = []
    with pytest.raises(Misfit) as e:
        ask("p", SCHEMA, backend=command(script), retry=POLICY, on_attempt=attempts.append)
    assert reason in e.value.reason and slept == [] and len(attempts) == 1


@pytest.mark.parametrize(
    "script",
    [
        "import sys; sys.exit(3)",
        'import json; print(json.dumps({"type": "result", "is_error": True, "result": "API overloaded"}))',
    ],
)
def test_command_that_fails_to_answer_is_a_transport_error_and_retried(slept, script):
    attempts = []
    with pytest.raises(TransportError):
        ask("p", SCHEMA, backend=command(script), retry=POLICY, on_attempt=attempts.append)
    assert slept == [2, 4] and [a.outcome for a in attempts] == ["transport"] * 3


def test_command_timeout_and_missing_program_are_transport_errors():
    with pytest.raises(TransportError, match="timed out"):
        ask("p", SCHEMA, backend=command("import time; time.sleep(5)"), timeout=0.5)
    with pytest.raises(TransportError, match="could not start"):
        ask("p", SCHEMA, backend=Command(argv=("/nonexistent/adhound-toy-program",)))


def test_command_takes_no_images():
    with pytest.raises(ValueError, match="image"):
        ask("p", SCHEMA, backend=command(ENVELOPE), images=["https://img.test/1.jpg"])


def test_errors_can_be_built_from_plain_values():
    assert str(TransportError("m")) == "m"
    r = RateLimited("m", retry_after=None, body="")
    s = StatusError("m", 500, body="b")
    f = Misfit("m", reason="r", raw="x")
    assert (r.retry_after, r.body, s.status, s.body, f.reason, f.raw) == (None, "", 500, "b", "r", "x")
    assert all(isinstance(e, AskError) for e in (r, s, f))


# --- round 2: clauses pinned, arguments checked ---


def test_on_attempt_is_called_before_the_sleep_each_attempt(slept, monkeypatch):
    events = []
    monkeypatch.setattr(asking, "_sleep", lambda s: events.append(("sleep", s)))
    script = Script(connect_error(), limited("3"), ok())
    ask("p", SCHEMA, backend=script.backend(), retry=POLICY, on_attempt=lambda a: events.append(("attempt", a.number, a.wait)))
    assert events == [("attempt", 1, 2), ("sleep", 2), ("attempt", 2, 3.0), ("sleep", 3.0), ("attempt", 3, None)]


def test_timeout_is_handed_to_httpx(monkeypatch):
    seen = []
    real = httpx.Client

    def spy(*a, **kw):
        seen.append(kw.get("timeout"))
        return real(*a, **kw)

    monkeypatch.setattr(httpx, "Client", spy)
    ask("p", SCHEMA, backend=Script(ok()).backend(), timeout=7.5)
    assert seen == [7.5]


def test_seconds_is_that_of_the_attempt_that_succeeded(monkeypatch):
    clock = iter([0.0, 100.0, 100.0, 103.0])
    monkeypatch.setattr(asking, "_sleep", lambda s: None)
    monkeypatch.setattr(time, "monotonic", lambda: next(clock))
    script = Script(connect_error(), ok())
    attempts = []
    result = ask("p", SCHEMA, backend=script.backend(), retry=POLICY, on_attempt=attempts.append)
    assert result["seconds"] == 3.0 and [a.seconds for a in attempts] == [100.0, 3.0]


def test_a_wait_equal_to_the_cap_sleeps_and_above_it_fails(slept):
    r, _ = call(Script(limited("10"), ok()))
    assert r["answer"] == GOOD and slept == [10.0]
    r, _ = call(Script(limited("10.5")))
    assert isinstance(r, RateLimited) and slept == [10.0]


def test_the_key_is_never_in_a_transport_error_message(monkeypatch):
    monkeypatch.setenv("TOY_KEY", "sekrit-value")
    script = Script(httpx.ConnectError("Bearer sekrit-value refused"))
    backend = Endpoint(base_url="https://router.test/v1", model="m", api_key_env="TOY_KEY", transport=httpx.MockTransport(script))
    with pytest.raises(TransportError) as e:
        ask("p", SCHEMA, backend=backend)
    assert "sekrit-value" not in str(e.value)


def test_the_key_is_never_in_a_bad_reply_message(monkeypatch):
    monkeypatch.setenv("TOY_KEY", "sekrit-value")
    script = Script(httpx.DecodingError("Bearer sekrit-value garbled"))
    backend = Endpoint(base_url="https://router.test/v1", model="m", api_key_env="TOY_KEY", transport=httpx.MockTransport(script))
    with pytest.raises(BadReply) as e:
        ask("p", SCHEMA, backend=backend)
    assert "sekrit-value" not in str(e.value) and "***" in str(e.value)


def test_the_normaliser_leaves_const_and_enum_values_alone():
    schema = {
        "type": "object",
        "properties": {
            "a": {"const": {"title": "t", "type": "object", "default": 1}},
            "b": {"enum": [{"title": "t", "minLength": 3}, "x"]},
        },
    }
    script = Script(ok())
    try:
        ask("p", schema, backend=script.backend())
    except Misfit:
        pass
    sent = json.loads(script.requests[0].content)["response_format"]["json_schema"]["schema"]["properties"]
    assert sent["a"] == {"const": {"title": "t", "type": "object", "default": 1}}
    assert sent["b"] == {"enum": [{"title": "t", "minLength": 3}, "x"]}


def test_the_api_key_is_not_in_the_endpoint_repr():
    assert "sekrit-value" not in repr(Endpoint(base_url="https://x.test/v1", model="m", api_key="sekrit-value"))


@pytest.mark.parametrize(
    "retry",
    [
        Retry(retries=-1),
        Retry(retries=1, transport_waits=(-1,)),
        Retry(retries=1, transport_waits=(math.nan,)),
        Retry(retries=1, transport_waits=(math.inf,)),
        Retry(retries=1, transport_waits=(1, -2)),
    ],
)
def test_a_negative_retries_or_unusable_wait_raises_before_any_request(retry):
    script = Script()
    with pytest.raises(ValueError, match="retries|transport_waits"):
        ask("p", SCHEMA, backend=script.backend(), retry=retry)
    assert script.requests == []


@pytest.mark.parametrize("url", ["ftp://x.test/v1", "router.test/v1", "https:///v1", "", "file:///etc"])
def test_a_base_url_that_is_not_http_with_a_host_raises_before_any_request(url):
    script = Script()
    backend = Endpoint(base_url=url, model="m", api_key="k", transport=httpx.MockTransport(script))
    with pytest.raises(ValueError, match="base_url"):
        ask("p", SCHEMA, backend=backend)
    assert script.requests == []


def test_the_key_is_in_no_part_of_the_formatted_exception_chain(monkeypatch):
    import traceback

    monkeypatch.setenv("TOY_KEY", "sekrit-value")
    script = Script(httpx.ConnectError("Bearer sekrit-value refused"))
    backend = Endpoint(base_url="https://router.test/v1", model="m", api_key_env="TOY_KEY", transport=httpx.MockTransport(script))
    with pytest.raises(TransportError) as e:
        ask("p", SCHEMA, backend=backend)
    chain = "".join(traceback.format_exception(e.value))
    assert "sekrit-value" not in chain and "refused" in chain


def test_retry_after_zero_sleeps_zero_and_retries(slept):
    result, attempts = call(Script(limited("0"), ok()))
    assert result["answer"] == GOOD and slept == [0.0]
    assert [(a.outcome, a.wait) for a in attempts] == [("rate_limited", 0.0), ("ok", None)]


# --- rate-limit fields, waits time.sleep cannot take, undecodable command output ---


@pytest.mark.parametrize(
    "retry",
    [
        Retry(retries=1, transport_waits=(0,), rate_limit_pause=-1),
        Retry(retries=1, transport_waits=(0,), rate_limit_pause=math.nan),
        Retry(retries=1, transport_waits=(0,), rate_limit_pause=math.inf),
        Retry(retries=1, transport_waits=(0,), rate_limit_pause=5, rate_limit_max_wait=-1),
        Retry(retries=1, transport_waits=(0,), rate_limit_pause=5, rate_limit_max_wait=math.nan),
        Retry(retries=1, transport_waits=(0,), rate_limit_pause=5, rate_limit_max_wait=math.inf),
        Retry(retries=1, transport_waits=(0,), rate_limit_max_wait=-0.5),
    ],
)
def test_a_negative_or_non_finite_rate_limit_field_raises_before_any_request(retry):
    script = Script()
    attempts = []
    with pytest.raises(ValueError, match="rate_limit"):
        ask("p", SCHEMA, backend=script.backend(), retry=retry, on_attempt=attempts.append)
    assert script.requests == [] and attempts == []


def test_zero_rate_limit_fields_are_accepted(slept):
    result, _ = call(Script(limited(), ok()), retry=Retry(retries=1, transport_waits=(0,), rate_limit_pause=0, rate_limit_max_wait=0))
    assert result["answer"] == GOOD and slept == [0]


@pytest.mark.parametrize("waits", [(1e30,), (1, 9223372037.0), (86400.001,), (0, 86401)])
def test_a_transport_wait_above_one_day_raises_before_any_request(waits):
    script = Script()
    with pytest.raises(ValueError, match="transport_waits"):
        ask("p", SCHEMA, backend=script.backend(), retry=Retry(retries=len(waits), transport_waits=waits))
    assert script.requests == []


def test_a_transport_wait_of_one_day_is_accepted(slept):
    result, _ = call(Script(connect_error(), ok()), retry=Retry(retries=1, transport_waits=(86400,)))
    assert result["answer"] == GOOD and slept == [86400]


@pytest.mark.parametrize(
    "header, retry",
    [
        ("1e30", Retry(retries=1, transport_waits=(0,), rate_limit_pause=5)),
        ("9223372037", Retry(retries=1, transport_waits=(0,), rate_limit_pause=5)),
        ("86400.5", Retry(retries=1, transport_waits=(0,), rate_limit_pause=5)),
        (None, Retry(retries=1, transport_waits=(0,), rate_limit_pause=1e30)),
        (None, Retry(retries=1, transport_waits=(0,), rate_limit_pause=86401)),
        ("Fri, 31 Dec 9999 23:59:59 GMT", Retry(retries=1, transport_waits=(0,), rate_limit_pause=5)),
    ],
)
def test_a_rate_limit_wait_above_one_day_fails_at_once_unslept(slept, header, retry):
    error, attempts = call(Script(limited(header), ok()), retry=retry)
    assert isinstance(error, RateLimited) and slept == [] and [a.wait for a in attempts] == [None]


def test_a_rate_limit_wait_of_one_day_is_slept(slept):
    result, _ = call(Script(limited("86400"), ok()), retry=Retry(retries=1, transport_waits=(0,), rate_limit_pause=5))
    assert result["answer"] == GOOD and slept == [86400.0]


def test_the_real_time_sleep_takes_the_one_day_cap():
    # time.sleep is not patched: the cap must be a wait the real time.sleep accepts. It sleeps rather
    # than raising OverflowError or OSError, so it is still running when the one-second timeout ends it.
    from adhound.asking import _MAX_WAIT

    assert _MAX_WAIT == 86400
    assert asking._sleep is time.sleep  # production waits are the real time.sleep
    with pytest.raises(subprocess.TimeoutExpired):
        subprocess.run([sys.executable, "-c", f"import time; time.sleep({_MAX_WAIT!r})"], capture_output=True, timeout=1, check=False)


def test_command_stdout_that_is_not_utf8_is_a_transport_error_and_retried(slept):
    attempts = []
    script = r"import sys; sys.stdout.buffer.write(b'{\"color\": \"r\xff\"}')"
    with pytest.raises(TransportError, match="UTF-8"):
        ask("p", SCHEMA, backend=command(script), retry=POLICY, on_attempt=attempts.append)
    assert slept == [2, 4] and [a.outcome for a in attempts] == ["transport"] * 3


def test_command_stderr_that_is_not_utf8_does_not_fail_an_answer():
    script = r'import sys, json; sys.stderr.buffer.write(b"warn \xff"); print(json.dumps({"color": "red", "n": 1}))'
    assert ask("p", SCHEMA, backend=command(script))["answer"] == {"color": "red", "n": 1}


def test_command_exit_message_survives_stderr_that_is_not_utf8():
    script = r'import sys; sys.stderr.buffer.write(b"boom \xff"); sys.exit(2)'
    with pytest.raises(TransportError, match="exited 2: boom"):
        ask("p", SCHEMA, backend=command(script))


def test_command_prompt_reaches_stdin_as_utf8(tmp_path):
    seen = tmp_path / "seen.bin"
    echo = f"""
import json, sys
open({str(seen)!r}, "wb").write(sys.stdin.buffer.read())
print(json.dumps({{"color": "red", "n": 1}}))
"""
    ask("Grüße ☃", SCHEMA, backend=command(echo))
    assert seen.read_bytes().startswith("Grüße ☃\n".encode())


def test_an_empty_command_argv_raises_value_error_before_running():
    attempts = []
    with pytest.raises(ValueError, match="argv"):
        ask("p", SCHEMA, backend=Command(argv=()), on_attempt=attempts.append)
    assert attempts == []



def test_a_transport_error_reaches_no_httpx_exception_through_cause_or_context(monkeypatch):
    monkeypatch.setenv("TOY_KEY", "sekrit-value")
    script = Script(httpx.ConnectError("Bearer sekrit-value refused"))
    backend = Endpoint(base_url="https://router.test/v1", model="m", api_key_env="TOY_KEY", transport=httpx.MockTransport(script))
    with pytest.raises(TransportError) as e:
        ask("p", SCHEMA, backend=backend)
    assert e.value.__cause__ is None and e.value.__context__ is None
    assert "sekrit-value" not in str(e.value) and "sekrit-value" not in repr(e.value) and "refused" in str(e.value)


@pytest.mark.parametrize(
    "backend",
    [
        Command(argv=(sys.executable, "-c", "import time; time.sleep(5)")),
        Command(argv=("/nonexistent/adhound-toy-program",)),
        Command(argv=(sys.executable, "-c", r"import sys; sys.stdout.buffer.write(b'\xff')")),
    ],
)
def test_a_command_transport_error_carries_no_cause_or_context(backend):
    with pytest.raises(TransportError) as e:
        ask("p", SCHEMA, backend=backend, timeout=0.5)
    assert e.value.__cause__ is None and e.value.__context__ is None


# --- the key is checked before any request; ask inside a caller's except block; a base_url httpx refuses ---

BAD_KEYS = {  # test id -> key; the ids keep the key itself out of pytest's output
    "trailing-newline": "sekrit-value\n",
    "trailing-crlf": "sekrit-value\r\n",
    "crlf-header-injection": "sekrit-value\r\nX-Injected: 1",
    "non-ascii": "sekrit-valué",
    "leading-space": " sekrit-value",
    "inner-space": "sekrit value",
    "trailing-tab": "sekrit-value\t",
}
BAD_FIELD_KEYS = {**BAD_KEYS, "null-byte": "sekrit\x00value", "delete-char": "sekrit\x7fvalue"}


def _traces(error: BaseException) -> str:
    """Everything of `error` a log line or traceback could show: str, repr, args and its __context__."""
    seen = [str(error), repr(error), repr(error.args)]
    if error.__context__ is not None:
        seen += [str(error.__context__), repr(error.__context__), repr(error.__context__.args)]
    return " ".join(seen)


@pytest.mark.parametrize("key", list(BAD_FIELD_KEYS.values()), ids=list(BAD_FIELD_KEYS))
def test_a_malformed_api_key_raises_value_error_naming_the_field_never_the_key(key):
    script = Script(ok())
    attempts = []
    backend = Endpoint(base_url="https://router.test/v1", model="m", api_key=key, transport=httpx.MockTransport(script))
    with pytest.raises(ValueError, match="api_key") as e:
        ask("p", SCHEMA, backend=backend, on_attempt=attempts.append)
    assert script.requests == [] and attempts == []
    assert "sekrit" not in _traces(e.value) and str(len(key)) not in str(e.value)


@pytest.mark.parametrize("key", list(BAD_KEYS.values()), ids=list(BAD_KEYS))
def test_a_malformed_key_in_the_environment_raises_value_error_naming_the_variable_never_the_key(monkeypatch, key):
    monkeypatch.setenv("TOY_KEY", key)
    script = Script(ok())
    attempts = []
    backend = Endpoint(base_url="https://router.test/v1", model="m", api_key_env="TOY_KEY", transport=httpx.MockTransport(script))
    with pytest.raises(ValueError, match="TOY_KEY") as e:
        ask("p", SCHEMA, backend=backend, on_attempt=attempts.append)
    assert script.requests == [] and attempts == []
    assert "sekrit" not in _traces(e.value) and str(len(key)) not in str(e.value)


def test_a_key_of_every_printable_ascii_character_but_space_is_sent_as_it_is():
    key = "".join(chr(c) for c in range(33, 127))
    script = Script(ok())
    backend = Endpoint(base_url="https://router.test/v1", model="m", api_key=key, transport=httpx.MockTransport(script))
    assert ask("p", SCHEMA, backend=backend)["answer"] == GOOD
    assert script.requests[0].headers["Authorization"] == f"Bearer {key}"


def test_inside_a_callers_except_block_the_context_is_the_callers_own_exception(monkeypatch):
    monkeypatch.setenv("TOY_KEY", "sekrit-value")
    script = Script(httpx.ConnectError("Bearer sekrit-value refused"))
    backend = Endpoint(base_url="https://router.test/v1", model="m", api_key_env="TOY_KEY", transport=httpx.MockTransport(script))
    own = RuntimeError("the caller's own")
    with pytest.raises(TransportError) as e:
        try:
            raise own
        except RuntimeError:
            ask("p", SCHEMA, backend=backend)
    assert e.value.__cause__ is None and e.value.__context__ is own and own.__context__ is None
    assert "sekrit-value" not in _traces(e.value)


def test_a_base_url_httpx_refuses_raises_httpx_invalid_url_before_any_request(slept):
    script = Script(ok())
    attempts = []
    backend = Endpoint(base_url="https://router.test:notaport/v1", model="m", api_key="k", transport=httpx.MockTransport(script))
    with pytest.raises(httpx.InvalidURL):
        ask("p", SCHEMA, backend=backend, retry=POLICY, on_attempt=attempts.append)
    assert script.requests == [] and attempts == [] and slept == []
