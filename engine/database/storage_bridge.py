"""Facade: re-exports from _storage_parts sub-package.
Original 3155-line file split.
"""
from ._storage_parts import *

# Module-level convenience references for the storage singleton's methods.
# Tests monkeypatch these as module attributes (e.g., bridge.storage.load_execution),
# so they must exist at the module level (not just on the StorageBridge instance).
load_execution = storage.load_execution
save_execution = storage.save_execution
