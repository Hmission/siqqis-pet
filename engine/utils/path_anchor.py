"""ADR-0308: Single source of truth for project root path resolution.

All startup scripts and infrastructure modules MUST use get_project_root()
instead of computing paths relative to __file__ or os.getcwd().
This eliminates os.chdir() global side effects and ensures consistent
path resolution regardless of process working directory.

Usage::
    from utils.path_anchor import get_project_root, PROJECT_ROOT

    # Function call (for lazy evaluation)
    root = get_project_root()

    # Module-level constant (for module-level path construction)
    templates_dir = PROJECT_ROOT / "lab" / "templates"
"""

from pathlib import Path


_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def get_project_root() -> Path:
    """Return the absolute project root directory.

    Resolves based on this module's file location, NOT the process CWD.
    Safe to call at any time -- result is cached at module load.
    """
    return _PROJECT_ROOT

#
# Module-level constant for direct import (avoids function call overhead)
PROJECT_ROOT = _PROJECT_ROOT
