#!/usr/bin/env python3
"""Patch standalone /opt/glass-bridge/app.py: pre-accept 4401 close -> HTTP 401 JSON + WWW-Authenticate."""

import shutil
from datetime import datetime
from pathlib import Path


def main():
    p = Path("/opt/glass-bridge/app.py")
    if not p.is_file():
        raise SystemExit(f"missing {p}")
    backup = p.with_suffix(f".py.bak.{int(datetime.now().timestamp())}")
    shutil.copy2(p, backup)

    text = p.read_text(encoding="utf-8")
    if "_glass_ws_deny_before_accept" in text:
        print("already patched, skip")
        return

    if "from starlette.responses import JSONResponse" not in text:
        needle = "from fastapi import"
        i = text.find(needle)
        if i < 0:
            raise SystemExit("cannot find fastapi import")
        j = text.find("\n", i)
        if j < 0:
            raise SystemExit("bad file")
        text = text[: j + 1] + "from starlette.responses import JSONResponse\n" + text[j + 1 :]

    marker = '@app.websocket("/glass/ws")'
    i = text.find(marker)
    if i < 0:
        raise SystemExit("cannot find glass ws route")

    helper = (
        '_WS_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": \'Bearer realm="glass-bridge"\'}\n\n\n'
        "async def _glass_ws_deny_before_accept(websocket, status_code: int, detail):\n"
        '    body = dict(detail) if isinstance(detail, dict) else {"message": str(detail)}\n'
        '    kwargs = {"status_code": status_code, "content": body}\n'
        "    if status_code == 401:\n"
        '        kwargs["headers"] = dict(_WS_UNAUTHORIZED_HEADERS)\n'
        '    if hasattr(websocket, "send_denial_response"):\n'
        "        resp = JSONResponse(**kwargs)\n"
        "        try:\n"
        "            await websocket.send_denial_response(resp)\n"
        "        except Exception:\n"
        '            await websocket.close(code=4401, reason="invalid_token")\n'
        "    else:\n"
        '        await websocket.close(code=4401, reason="invalid_token")\n\n\n'
    )
    text = text[:i] + helper + text[i:]

    old = 'await websocket.close(code=4401, reason="invalid_token")'
    new = (
        "await _glass_ws_deny_before_accept(\n"
        "            websocket,\n"
        "            401,\n"
        '            {"code": "invalid_token", "message": "invalid_token"},\n'
        "        )"
    )
    n = text.count(old)
    if n != 3:
        raise SystemExit(f"expected 3x {old!r}, found {n}")
    text = text.replace(old, new)

    p.write_text(text, encoding="utf-8")
    print("ok backup=", backup)


if __name__ == "__main__":
    main()
