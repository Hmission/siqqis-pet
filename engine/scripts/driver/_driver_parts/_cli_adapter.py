# ─────────────────────────────────────────────────────────
# _cli_adapter facade — ADR-0230 P2-4 二次拆分
# CursorCLIAdapter → _cli_adapter_cursor.py
# PromptForwarder + constants → _cli_adapter_forwarder.py
# ─────────────────────────────────────────────────────────
from ._cli_adapter_cursor import *
from ._cli_adapter_forwarder import *
