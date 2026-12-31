"""Process-isolated launcher for one J.A.R.V.I.S plugin invocation.

This is crash/namespace isolation only, NOT a Windows security sandbox.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path


def main() -> int:
    # Windows console code pages may not encode plugin responses in Russian.
    # The parent process exchanges UTF-8 JSON, so force UTF-8 on all stdio streams.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) != 2:
        return 2
    plugin_path = Path(sys.argv[1]).resolve()
    spec = importlib.util.spec_from_file_location("jarvis_external_plugin", plugin_path)
    if spec is None or spec.loader is None:
        return 3
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    handler = getattr(module, "handle", None)
    if not callable(handler):
        return 4
    request = json.loads(sys.stdin.readline())
    result = handler(request["command"])
    if not isinstance(result, str):
        result = "Плагин вернул ответ неверного типа."
    print(json.dumps({"result": result}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        raise SystemExit(1)
