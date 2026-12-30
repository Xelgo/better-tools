"""Only load installed IDE code. A workspace is never an extension search path."""
import importlib.util
import os
from pathlib import Path
import sys

from storage import root_key


def development_install(checkout):
    home = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    return home / "BetterTools" / "reader" / root_key(checkout) / "v1"


def installation():
    reader = Path(__file__).resolve().parent
    if reader.parts[-4:] == ("ide", "packages", "desktop", "one-c"):
        return development_install(reader.parents[3])
    return reader / "native"


def load():
    if os.getenv("BT_DISABLE_RUST") == "1":
        return None
    path = installation() / ("bt_reader.pyd" if sys.platform == "win32" else "bt_reader.so")
    if not path.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("bt_reader", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module if module.API_VERSION == 1 and hasattr(module, "versions") else None
    except (ImportError, OSError, AttributeError) as error:
        print(f"BetterTools Rust: {error}", file=sys.stderr)


core = load()
SEARCH_WASM = installation() / "tree_search.wasm"
SOURCE_WATCH = installation() / "bt_source_watch.exe"
GIT_WORKER = installation() / ("bt_git.exe" if os.name == "nt" else "bt_git")
