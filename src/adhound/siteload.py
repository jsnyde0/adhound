"""Load a site file by name: from the caller's folders first, then the toolkit's sites package."""

import importlib
import importlib.util
import re
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType

_NAME = re.compile(r"[a-z_][a-z0-9_]*")


def load(name: str, folders: Iterable[Path] = ()) -> ModuleType:
    """The site file `name`: <folder>/<name>.py in the first of `folders` that has it, else
    adhound.sites.<name>. A site file must define listings(source, fetch)."""
    if not _NAME.fullmatch(name):
        raise ValueError(f"site name must be a lowercase Python identifier, got {name!r}")
    module = None
    for folder in folders:
        path = Path(folder) / f"{name}.py"
        if path.is_file():
            spec = importlib.util.spec_from_file_location(f"adhound_site_{name}", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            break
    if module is None:
        try:
            module = importlib.import_module(f"adhound.sites.{name}")
        except ModuleNotFoundError as e:
            if e.name != f"adhound.sites.{name}":
                raise
            where = ", ".join(str(f) for f in folders) or "no caller folder"
            raise LookupError(f"no site file {name!r} (looked in {where} and adhound.sites)") from None
    if not callable(getattr(module, "listings", None)):
        raise LookupError(f"site file {name!r} defines no listings(source, fetch)")
    return module


def default_folders(sites: Path | None = None) -> list[Path]:
    """The caller's site folders: --sites when given, else ./sites when it exists."""
    if sites is not None:
        return [sites]
    here = Path.cwd() / "sites"
    return [here] if here.is_dir() else []
