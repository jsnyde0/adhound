"""watch.toml: what one watch looks for. Unknown keys fail loud.

    site = "kleinanzeigen"          # the site file to list and detail with
    urls = ["https://..."]          # one or more search URLs pasted from the browser
    max_price = 400                 # optional: drop cards priced above this
    drop_words = ["broken"]         # optional: drop cards whose title or text holds one of these
    photos = 0                      # optional: image URLs per listing sent to the model
                                    #   (endpoint only: the command backend takes no
                                    #   images, so photos > 0 with it fails before any fetch)

    [model]                         # optional: where the judge's model call goes
    backend = "command"             # "command" (default) or "endpoint"
    command = ["claude", "-p", ...] # the command backend's argv (default: DEFAULT_COMMAND)
    base_url = "https://.../v1"     # endpoint: the base URL, or base_url_env = "VAR" naming
                                    #   the environment variable that holds it
    model = "provider/model-name"   # endpoint: the model
    api_key_env = "VAR"             # endpoint: the environment variable that holds the key
    timeout = 120                   # optional: seconds per attempt

The goal file is goal.md beside watch.toml.
"""

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from adhound.asking import Command, Endpoint

FILE = "watch.toml"
GOAL = "goal.md"
DEFAULT_COMMAND = (
    "claude", "-p", "--model", "haiku", "--output-format", "json",
    "--tools", "", "--no-session-persistence", "--setting-sources", "", "--json-schema", "{schema}",
)  # fmt: skip
BACKENDS = ("command", "endpoint")


@dataclass(frozen=True)
class Model:
    """The [model] table: which backend the judge uses, and each backend's settings."""

    backend: str = "command"
    command: tuple[str, ...] = DEFAULT_COMMAND
    base_url: str | None = None
    base_url_env: str | None = None
    model: str | None = None
    api_key_env: str | None = None
    timeout: float = 120.0

    def make(self, backend: str | None = None) -> Endpoint | Command:
        """The backend to hand to ask: this table's, or `backend` when given ("command" | "endpoint")."""
        which = backend or self.backend
        if which not in BACKENDS:
            raise ValueError(f"backend must be one of {', '.join(BACKENDS)}, got {which!r}")
        if which == "command":
            return Command(argv=tuple(self.command))
        missing = [k for k in ("model", "api_key_env") if not getattr(self, k)]
        if (self.base_url is None) == (self.base_url_env is None):
            missing.insert(0, "exactly one of base_url / base_url_env")
        if missing:
            raise ValueError(f"[model] needs {', '.join(missing)} for the endpoint backend")
        base_url = self.base_url
        if base_url is None:
            base_url = os.environ.get(self.base_url_env, "")
            if not base_url:
                raise ValueError(f"the base URL variable {self.base_url_env} is not set or empty")
        return Endpoint(base_url=base_url, model=self.model, api_key_env=self.api_key_env)


_MODEL_KEYS = {"backend", "command", "base_url", "base_url_env", "model", "api_key_env", "timeout"}


def load_model(data: dict, where: str = "[model]") -> Model:
    """A Model from a [model] table (or the same keys from the command line). Unknown keys fail loud."""
    if not isinstance(data, dict):
        raise ValueError(f"{where} must be a table")
    unknown = sorted(set(data) - _MODEL_KEYS)
    if unknown:
        raise ValueError(f"{where}: unknown key(s) {', '.join(unknown)} (known: {', '.join(sorted(_MODEL_KEYS))})")
    backend = data.get("backend", "command")
    if backend not in BACKENDS:
        raise ValueError(f"{where}: backend must be one of {', '.join(BACKENDS)}")
    command = data.get("command", DEFAULT_COMMAND)
    if not isinstance(command, (list, tuple)) or not command or not all(isinstance(a, str) for a in command):
        raise ValueError(f"{where}: command must be a non-empty list of strings")
    for k in ("base_url", "base_url_env", "model", "api_key_env"):
        if k in data and (not isinstance(data[k], str) or not data[k]):
            raise ValueError(f"{where}: {k} must be a non-empty string")
    timeout = data.get("timeout", 120.0)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ValueError(f"{where}: timeout must be a number of seconds above 0")
    return Model(backend, tuple(command), data.get("base_url"), data.get("base_url_env"), data.get("model"), data.get("api_key_env"), float(timeout))


@dataclass(frozen=True)
class Watch:
    folder: Path
    site: str
    urls: list[str]
    max_price: float | None = None
    drop_words: list[str] = field(default_factory=list)
    photos: int = 0
    model: Model = field(default_factory=Model)

    def goal(self) -> str:
        """The goal file's text; a watch without one cannot be judged."""
        path = self.folder / GOAL
        if not path.is_file():
            raise ValueError(f"{path}: no goal file; write what you look for there (see the examples)")
        return path.read_text()


_KEYS = {"site", "urls", "max_price", "drop_words", "photos", "model"}


def load(folder: Path) -> Watch:
    folder = Path(folder)
    path = folder / FILE
    data = tomllib.loads(path.read_text())
    unknown = sorted(set(data) - _KEYS)
    if unknown:
        raise ValueError(f"{path}: unknown key(s) {', '.join(unknown)} (known: {', '.join(sorted(_KEYS))})")
    site = data.get("site")
    if not isinstance(site, str) or not site:
        raise ValueError(f"{path}: site must be a site file name")
    urls = data.get("urls")
    if not isinstance(urls, list) or not urls or not all(isinstance(u, str) and u for u in urls):
        raise ValueError(f"{path}: urls must be a non-empty list of search URLs")
    max_price = data.get("max_price")
    if max_price is not None and (isinstance(max_price, bool) or not isinstance(max_price, (int, float))):
        raise ValueError(f"{path}: max_price must be a number")
    words = data.get("drop_words", [])
    if not isinstance(words, list) or not all(isinstance(w, str) for w in words):
        raise ValueError(f"{path}: drop_words must be a list of strings")
    photos = data.get("photos", 0)
    if isinstance(photos, bool) or not isinstance(photos, int) or photos < 0:
        raise ValueError(f"{path}: photos must be a whole number >= 0")
    model = load_model(data.get("model", {}), f"{path}: [model]")
    return Watch(folder, site, urls, max_price, words, photos, model)
