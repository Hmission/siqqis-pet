"""
一键启动「测试环境（8001 + FRP）」的启动器。
可被 PyInstaller 打成 .exe，将生成的 exe 放在项目根目录，双击即可运行 一键启动测试环境.bat。
"""

import subprocess
import sys
from pathlib import Path

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


def main() -> int:
    root = _project_root()
    bat = root / "一键启动测试环境.bat"
    if not bat.exists():
        print(f"未找到：{bat}")
        print("请将此 exe 放在项目根目录（与 一键启动测试环境.bat 同级）。")
        input("按回车退出...")
        return 1
    return subprocess.run(
        ["cmd", "/c", str(bat)],
        cwd=str(root),
        creationflags=_NO_WINDOW,
    ).returncode


if __name__ == "__main__":
    sys.exit(main())
