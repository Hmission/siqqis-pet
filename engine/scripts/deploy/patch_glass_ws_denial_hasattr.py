#!/usr/bin/env python3
"""Starlette 0.27 无 send_denial_response：用 hasattr 跳过，直接 close，避免 500。"""

from pathlib import Path


def main():
    p = Path("/opt/glass-bridge/app.py")
    t = p.read_text(encoding="utf-8")
    old = (
        "async def _glass_ws_deny_before_accept(websocket, status_code: int, detail):\n"
        '    body = dict(detail) if isinstance(detail, dict) else {"message": str(detail)}\n'
        '    kwargs = {"status_code": status_code, "content": body}\n'
        "    if status_code == 401:\n"
        '        kwargs["headers"] = dict(_WS_UNAUTHORIZED_HEADERS)\n'
        "    resp = JSONResponse(**kwargs)\n"
        "    try:\n"
        "        await websocket.send_denial_response(resp)\n"
        "    except Exception:\n"
        '        await websocket.close(code=4401, reason="invalid_token")\n'
    )
    new = (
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
        '        await websocket.close(code=4401, reason="invalid_token")\n'
    )
    old_rt = (
        "async def _glass_ws_deny_before_accept(websocket, status_code: int, detail):\n"
        '    body = dict(detail) if isinstance(detail, dict) else {"message": str(detail)}\n'
        '    kwargs = {"status_code": status_code, "content": body}\n'
        "    if status_code == 401:\n"
        '        kwargs["headers"] = dict(_WS_UNAUTHORIZED_HEADERS)\n'
        "    resp = JSONResponse(**kwargs)\n"
        "    try:\n"
        "        await websocket.send_denial_response(resp)\n"
        "    except RuntimeError:\n"
        "        # uvicorn<0.29 / 无 websocket.http.response 扩展（常见于 Py3.7 环境）\n"
        '        await websocket.close(code=4401, reason="invalid_token")\n'
    )
    if old in t:
        t = t.replace(old, new, 1)
    elif old_rt in t:
        t = t.replace(old_rt, new, 1)
    else:
        raise SystemExit("old deny block not found")
    p.write_text(t, encoding="utf-8")
    print("ok hasattr deny")


if __name__ == "__main__":
    main()
