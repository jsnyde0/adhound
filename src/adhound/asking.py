"""ask: one model call that returns an answer fitting a JSON schema, or raises.

Base install: httpx is the only dependency. Two backends give the same return shape:
an OpenAI-compatible chat-completions endpoint, or a command that reads the prompt on stdin
and prints JSON. The retry loop lives here and is set wholly by the caller (Retry).
"""

import base64
import datetime as dt
import email.utils
import json
import math
import os
import re
import subprocess
import time
import urllib.parse
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import httpx

# --- configuration ---


@dataclass(frozen=True)
class Endpoint:
    """An OpenAI-compatible endpoint: ask POSTs {base_url}/chat/completions."""

    base_url: str
    model: str
    api_key: str | None = field(default=None, repr=False)  # give exactly one of api_key / api_key_env
    api_key_env: str | None = None  # name of the environment variable holding the key
    transport: httpx.BaseTransport | None = None  # tests hand in httpx.MockTransport


@dataclass(frozen=True)
class Command:
    """A program that reads the prompt on stdin and prints JSON on stdout.

    An argv item "{schema}" is replaced by the normalised schema as JSON; the prompt on stdin
    always ends with the schema too, so a command that takes no schema option still sees it.
    stdout is either the answer itself or an envelope {"type": "result", "is_error", "result",
    "structured_output"?, "usage"?, "modelUsage"?} as `claude -p --output-format json` prints.
    A command takes no images.
    """

    argv: tuple[str, ...]


@dataclass(frozen=True)
class Retry:
    retries: int = 0  # ONE budget shared by transport errors and rate limits
    transport_waits: tuple[float, ...] = ()  # seconds before retry 1, 2, ...; needs len >= retries
    rate_limit_pause: float | None = None  # None: a 429 is never retried
    rate_limit_max_wait: float | None = None  # a rate-limit wait above this fails at once, unslept


# --- errors ---


class AskError(Exception):
    """A call that was made and failed. str(e) is the message it was built with."""


class TransportError(AskError):
    """No usable reply: any httpx.HTTPError while sending or reading other than BadReply's two; a command that failed to answer."""


class BadReply(AskError):
    """The endpoint answered, but with nothing ask can read: a body that does not decode (httpx.DecodingError)
    or redirects past httpx's limit (httpx.TooManyRedirects). Never retried."""


class RateLimited(AskError):
    def __init__(self, message: str, retry_after: float | None = None, body: str = ""):
        super().__init__(message)
        self.retry_after = retry_after
        self.body = body


class StatusError(AskError):
    """Any final status outside 200-299 other than 429."""

    def __init__(self, message: str, status: int, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


class Misfit(AskError):
    """A reply came back and does not fit."""

    def __init__(self, message: str, reason: str = "", raw: str = ""):
        super().__init__(message)
        self.reason = reason
        self.raw = raw


@dataclass(frozen=True)
class Attempt:
    number: int  # 1-based
    seconds: float  # wall time of this attempt
    outcome: str  # "ok" | "transport" | "bad_reply" | "rate_limited" | "status" | "misfit"
    error: AskError | None  # None when outcome is "ok"
    wait: float | None  # seconds ask will now sleep before the next attempt; None when no retry follows


_MAX_WAIT = 86400  # one day: the longest wait ask sleeps; well inside what time.sleep takes on any platform
_sleep = time.sleep  # the one place ask waits; tests patch this seam, not time.sleep, which the standard library also calls

_OUTCOME = {TransportError: "transport", BadReply: "bad_reply", RateLimited: "rate_limited", StatusError: "status", Misfit: "misfit"}


# --- the call ---


def ask(
    prompt: str,
    schema: dict,
    *,
    backend: Endpoint | Command,
    images: Sequence[str | bytes] = (),
    retry: Retry = Retry(),
    timeout: float = 60.0,
    on_attempt: Callable[[Attempt], None] | None = None,
) -> dict:
    """One model call that returns an answer fitting `schema`, or raises.

    Returns {"answer", "raw", "usage", "model", "seconds"}. Raises only AskError subclasses
    for a failed call; wrong arguments raise ValueError before any request. Retries transport
    errors and rate limits only, as `retry` says; never another status, a BadReply or a Misfit.
    """
    if retry.retries < 0:
        raise ValueError(f"Retry(retries={retry.retries}) must be 0 or more")
    if any(not math.isfinite(w) or w < 0 or w > _MAX_WAIT for w in retry.transport_waits):
        raise ValueError(f"Retry transport_waits must be finite, 0 or more and at most {_MAX_WAIT} (one day), got {retry.transport_waits}")
    for name in ("rate_limit_pause", "rate_limit_max_wait"):
        value = getattr(retry, name)
        if value is not None and (not math.isfinite(value) or value < 0):
            raise ValueError(f"Retry {name} must be None or finite and 0 or more, got {value}")
    if len(retry.transport_waits) < retry.retries:
        raise ValueError(f"Retry(retries={retry.retries}) needs that many transport_waits, got {len(retry.transport_waits)}")
    urls = [_image_url(i) for i in images]
    title = schema.get("title") if isinstance(schema.get("title"), str) else None
    wire = _normalise(schema)
    if isinstance(backend, Command):
        if urls:
            raise ValueError("the command backend takes no images; use an endpoint, or photos = 0")
        if not backend.argv:
            raise ValueError("Command argv is empty; give the program to run")
        attempt_once = lambda: _command_attempt(backend, prompt, wire, timeout)  # noqa: E731
    else:
        _check_base_url(backend.base_url)
        key = _key(backend)
        attempt_once = lambda: _endpoint_attempt(backend, key, prompt, urls, title, wire, timeout)  # noqa: E731

    used, number = 0, 0
    while True:
        number += 1
        start = time.monotonic()
        error: AskError | None = None
        try:
            raw, usage, model = attempt_once()
            answer = _fit(raw, schema, title)
        except AskError as e:
            error = e
        seconds = time.monotonic() - start
        wait = None if error is None else _wait(error, retry, used)
        if on_attempt is not None:
            outcome = "ok" if error is None else _OUTCOME[type(error)]
            on_attempt(Attempt(number, seconds, outcome, error, wait))
        if error is None:
            return {"answer": answer, "raw": raw, "usage": usage, "model": model, "seconds": seconds}
        if wait is None:
            raise error
        _sleep(wait)
        used += 1


def _wait(error: AskError, retry: Retry, used: int) -> float | None:
    """Seconds to sleep before the next attempt, or None when no retry follows (Contract 2.2 step 2)."""
    if isinstance(error, (Misfit, StatusError, BadReply)) or used == retry.retries:
        return None
    if isinstance(error, TransportError):
        return retry.transport_waits[used]
    if retry.rate_limit_pause is None:
        return None
    wait = error.retry_after if error.retry_after is not None else retry.rate_limit_pause
    if not math.isfinite(wait) or wait > _MAX_WAIT or (retry.rate_limit_max_wait is not None and wait > retry.rate_limit_max_wait):
        return None
    return wait


def _retry_after(header: str | None) -> float | None:
    """Retry-After as seconds (Contract 2.2 table); None when missing or unusable."""
    if header is None:
        return None
    try:
        seconds = float(header)
    except ValueError:
        pass
    else:
        if math.isnan(seconds) or seconds == math.inf:
            return math.inf
        return None if seconds < 0 else seconds
    try:
        when = email.utils.parsedate_to_datetime(header)
    except (TypeError, ValueError, IndexError):
        return None
    if when.tzinfo is None:
        return None
    return max(0.0, (when - dt.datetime.now(dt.UTC)).total_seconds())


# --- endpoint backend ---


def _check_base_url(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"base_url must be an http(s) URL with a host, got {url!r}")


def _key(backend: Endpoint) -> str:
    if (backend.api_key is None) == (backend.api_key_env is None):
        raise ValueError("give exactly one of api_key / api_key_env")
    if backend.api_key is not None:
        key, where = backend.api_key, "api_key"
        if not key:
            raise ValueError("api_key is empty")
    else:
        key, where = os.environ.get(backend.api_key_env, ""), f"the key variable {backend.api_key_env}"
        if not key:
            raise ValueError(f"{where} is not set or empty")
    if not all("!" <= c <= "~" for c in key):  # the message never holds the key or its length
        raise ValueError(f"{where} must be printable ASCII with no whitespace or control characters")
    return key


def _endpoint_attempt(backend: Endpoint, key: str, prompt: str, urls: list[str], title, wire: dict, timeout: float):
    content = prompt if not urls else [{"type": "text", "text": prompt}] + [
        {"type": "image_url", "image_url": {"url": u}} for u in urls
    ]
    body = {
        "model": backend.model,
        "messages": [{"role": "user", "content": content}],
        "response_format": {"type": "json_schema", "json_schema": {"name": title or "answer", "strict": True, "schema": wire}},
    }
    client = httpx.Client(transport=backend.transport, timeout=timeout, follow_redirects=True)
    with client:
        request = client.build_request(
            "POST", backend.base_url.rstrip("/") + "/chat/completions", json=body, headers={"Authorization": f"Bearer {key}"}
        )
        failed = None
        try:
            response = client.send(request)
            text = response.text
        except (httpx.DecodingError, httpx.TooManyRedirects) as e:  # data integrity, not transport (Contract 2.4)
            reason = str(e).replace(key, "***") if key else str(e)
            failed = BadReply(f"the model endpoint sent a reply ask cannot use: {type(e).__name__}: {reason}")
        except httpx.HTTPError as e:
            reason = str(e).replace(key, "***") if key else str(e)
            failed = TransportError(f"the model call failed in transport: {type(e).__name__}: {reason}")
        if failed is not None:  # raised outside the except so no __context__ reaches the httpx error
            raise failed
    status = response.status_code
    if status == 429:
        raise RateLimited(f"the model endpoint rate-limited the call (HTTP 429): {text[:300]}", _retry_after(response.headers.get("Retry-After")), text)
    if not 200 <= status < 300:
        raise StatusError(f"the model endpoint answered HTTP {status}: {text[:300]}", status, text)
    try:
        data = json.loads(text)
        message = data["choices"][0]["message"]
        reply = message.get("content")
        refusal = message.get("refusal")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise _misfit(title, "the body is not a chat completion with a text reply", text) from None
    if refusal:
        raise _misfit(title, f"the model refused: {refusal}", text)
    if reply is not None and not isinstance(reply, str):
        raise _misfit(title, "the body is not a chat completion with a text reply", text)
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    model = data.get("model") if isinstance(data.get("model"), str) and data.get("model") else backend.model
    return reply or "", usage, model


# --- command backend ---


def _command_attempt(backend: Command, prompt: str, wire: dict, timeout: float):
    schema_text = json.dumps(wire)
    argv = [schema_text if a == "{schema}" else a for a in backend.argv]
    stdin = f"{prompt}\n\nReply with one JSON object only, no prose, matching this JSON schema:\n{schema_text}\n"
    failed = None
    try:
        done = subprocess.run(argv, input=stdin.encode(), capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        failed = f"the model command timed out after {timeout:g} s: {argv[0]}"
    except OSError as e:
        failed = f"the model command could not start: {argv[0]}: {e}"
    if failed is not None:  # raised outside the except so the error carries no __context__
        raise TransportError(failed)
    if done.returncode != 0:
        said = (done.stderr or done.stdout).decode(errors="replace").strip()
        raise TransportError(f"the model command exited {done.returncode}: {said[:300]}")
    try:
        out = done.stdout.decode().strip()
    except UnicodeDecodeError as e:
        failed = f"the model command printed stdout that is not UTF-8: {argv[0]}: {e}"
    if failed is not None:
        raise TransportError(failed)
    try:
        data = json.loads(out)
    except ValueError:
        return out, {}, argv[0]
    if not (isinstance(data, dict) and data.get("type") == "result" and "result" in data):
        return out, {}, argv[0]
    if data.get("is_error"):
        raise TransportError(f"the model command reported an error: {str(data.get('result'))[:300]}")
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    models = data.get("modelUsage") if isinstance(data.get("modelUsage"), dict) else {}
    model = next(iter(models), argv[0])
    if data.get("structured_output") is not None:
        return json.dumps(data["structured_output"], ensure_ascii=False), usage, model
    reply = data["result"]
    return (reply if isinstance(reply, str) else json.dumps(reply)), usage, model


# --- images ---

_SIGNATURES = (
    (b"\xff\xd8\xff", "jpeg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
)


def _image_url(image: str | bytes) -> str:
    if isinstance(image, str):
        return image
    kind = next((k for sig, k in _SIGNATURES if image.startswith(sig)), None)
    if kind is None and image[:4] == b"RIFF" and image[8:12] == b"WEBP":
        kind = "webp"
    if kind is None:
        raise ValueError("image bytes are not JPEG, PNG, WebP or GIF")
    return f"data:image/{kind};base64,{base64.b64encode(image).decode()}"


# --- the answer: parse and check ---


def _misfit(title: str | None, reason: str, raw: str) -> Misfit:
    return Misfit(f"the model's reply did not fit {title or 'the schema'}: {reason}", reason=reason, raw=raw)


def _fit(raw: str, schema: dict, title: str | None):
    if not raw.strip():
        raise _misfit(title, "the reply is empty", raw)
    try:
        answer = json.loads(raw)
    except ValueError:
        raise _misfit(title, "the reply is not JSON", raw) from None
    problem = _check(answer, schema, schema, "")
    if problem:
        raise _misfit(title, problem, raw)
    return answer


_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and float(v).is_integer(),
}


def _resolve(ref: str, root: dict) -> dict:
    node = root
    for part in ref.removeprefix("#/").split("/"):
        node = node[part]
    return node


def _check(value, schema: dict, root: dict, path: str) -> str | None:
    """The first way `value` fails the strict subset, as '<path>: <reason>', or None."""
    where = path or "the answer"
    if "$ref" in schema:
        problem = _check(value, _resolve(schema["$ref"], root), root, path)
        if problem:
            return problem
    if "anyOf" in schema and not any(_check(value, s, root, path) is None for s in schema["anyOf"]):
        return f"{where}: fits none of the allowed shapes"
    kinds = schema.get("type")
    if kinds is not None:
        kinds = [kinds] if isinstance(kinds, str) else kinds
        if not any(_TYPES[k](value) for k in kinds):
            return f"{where}: expected {' or '.join(kinds)}, got {json.dumps(value)[:60]}"
    if "const" in schema and value != schema["const"]:
        return f"{where}: expected {json.dumps(schema['const'])}, got {json.dumps(value)[:60]}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where}: {json.dumps(value)[:60]} is not one of {json.dumps(schema['enum'])}"
    if isinstance(value, dict) and (kinds is None or "object" in kinds):
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                return f'{where}: missing "{name}"'
        if schema.get("additionalProperties") is False:
            extra = [k for k in value if k not in props]
            if extra:
                return f'{where}: unexpected "{extra[0]}"'
        for name, sub in props.items():
            if name in value:
                problem = _check(value[name], sub, root, f"{path}.{name}" if path else name)
                if problem:
                    return problem
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            problem = _check(item, schema["items"], root, f"{path}[{i}]")
            if problem:
                return problem
    return None


# --- the schema as sent strict (Contract 2.5) ---

_DROP = {"title", "$schema", "discriminator", "default"}
_REFUSED = {
    "minLength", "maxLength", "patternProperties", "unevaluatedProperties", "propertyNames", "minProperties",
    "maxProperties", "unevaluatedItems", "contains", "minContains", "maxContains", "uniqueItems",
}  # fmt: skip
_FORMATS = {"date-time", "time", "date", "duration", "email", "hostname", "ipv4", "ipv6", "uuid"}
_LOOKAROUND = re.compile(r"\(\?<?[=!]")


def _normalise(node):
    """A copy of `node` as strict mode takes it; the caller's schema is left as it is."""
    if isinstance(node, list):
        return [_normalise(n) for n in node]
    if not isinstance(node, dict):
        return node
    out, moved = {}, []
    for k, v in node.items():
        if k in _DROP:
            continue
        if k in _REFUSED or (k == "format" and v not in _FORMATS) or (k == "pattern" and _LOOKAROUND.search(str(v))):
            moved.append(f"{k}={v}")
            continue
        if k in ("const", "enum"):
            out[k] = v
        elif k in ("properties", "$defs", "definitions"):
            out[k] = {name: _normalise(sub) for name, sub in v.items()}
        elif k == "oneOf":
            out["anyOf"] = _normalise(v)
        else:
            out[k] = _normalise(v)
    if moved:
        out["description"] = " ".join(filter(None, [out.get("description"), *moved]))
    if "$ref" in out and len(out) > 1:
        out["anyOf"] = [{"$ref": out.pop("$ref")}] + out.get("anyOf", [])
    if out.get("type") == "object" or "properties" in out:
        out.setdefault("properties", {})
        out["required"] = list(out["properties"])
        out["additionalProperties"] = False
    return out
