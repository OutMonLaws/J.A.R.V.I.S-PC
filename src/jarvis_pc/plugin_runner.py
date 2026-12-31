"""Minimal stdlib-only entry point executed inside a Windows AppContainer."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

MAX_REQUEST_BYTES = 64 * 1024
MAX_RESULT_CHARS = 16 * 1024


def main() -> int:
    if len(sys.argv) != 4:
        return 2
    plugin_path, request_path, response_path = map(Path, sys.argv[1:])
    if plugin_path.is_symlink() or request_path.is_symlink() or response_path.is_symlink():
        return 3
    if request_path.stat().st_size > MAX_REQUEST_BYTES:
        return 4
    request = json.loads(request_path.read_text(encoding="utf-8"))
    command = request.get("command")
    if not isinstance(command, str) or len(command) > 4096:
        return 5

    spec = importlib.util.spec_from_file_location("jarvis_external_plugin", plugin_path)
    if spec is None or spec.loader is None:
        return 6
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    handler = getattr(module, "handle", None)
    if not callable(handler):
        return 7
    result = handler(command)
    if not isinstance(result, str):
        result = "Плагин вернул ответ неверного типа."
    if len(result) > MAX_RESULT_CHARS:
        return 8
    response_path.write_text(
        json.dumps({"result": result}, ensure_ascii=False), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        # Error details stay in the exit status; do not expose arbitrary plugin
        # exception text to the parent process or the user interface.
        print(type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)
