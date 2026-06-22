#!/usr/bin/env python3
"""
安装 Git hooks 到 .git/hooks/ 目录。

用法:
    python scripts/install_hooks.py
"""

import os
import shutil
import stat
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HOOKS_SOURCE_DIR = PROJECT_ROOT / "hooks"
GIT_HOOKS_DIR = PROJECT_ROOT / ".git" / "hooks"


def install_hook(hook_name: str) -> bool:
    """将 hook 从 hooks/ 复制到 .git/hooks/ 并设置可执行权限。"""
    source = HOOKS_SOURCE_DIR / hook_name
    target = GIT_HOOKS_DIR / hook_name

    if not source.exists():
        print(f"[ERROR] Hook source not found: {source}")
        return False

    # 确保 .git/hooks/ 目录存在
    GIT_HOOKS_DIR.mkdir(parents=True, exist_ok=True)

    # 复制文件
    shutil.copy2(source, target)

    # 设置可执行权限（Unix 系统）
    if os.name != "nt":
        target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    print(f"  [OK] {hook_name} -> {target}")
    return True


def main() -> int:
    print("[install_hooks] Installing Git hooks...")
    print(f"  Source: {HOOKS_SOURCE_DIR}")
    print(f"  Target: {GIT_HOOKS_DIR}")
    print()

    if not (PROJECT_ROOT / ".git").exists():
        print("[ERROR] Not a git repository. Run this script from the project root.")
        return 1

    if not HOOKS_SOURCE_DIR.exists():
        print(f"[ERROR] Hooks directory not found: {HOOKS_SOURCE_DIR}")
        return 1

    hooks = [f.name for f in HOOKS_SOURCE_DIR.iterdir() if f.is_file() and not f.name.startswith(".")]

    if not hooks:
        print("[WARN] No hooks found in hooks/ directory.")
        return 0

    success = True
    for hook_name in sorted(hooks):
        if not install_hook(hook_name):
            success = False

    print()
    if success:
        print("[OK] All hooks installed successfully.")
        print("     Quality check will run automatically on 'git push'.")
        print("     Use 'git push --no-verify' to skip checks in emergencies.")
    else:
        print("[ERROR] Some hooks failed to install.")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
