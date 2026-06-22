#!/usr/bin/env python3
"""
本地质量检查脚本 - 在 git push 前自动运行代码检查和单元测试。

用法:
    python scripts/quality_check.py          # 运行所有检查
    python scripts/quality_check.py --fix    # 运行 ruff 并自动修复可修复的问题
"""

import io
import shutil
import subprocess
import sys
from pathlib import Path

# 强制 UTF-8 输出，解决 Windows GBK 编码问题
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# 项目根目录（quality_check.py 位于 scripts/ 下）
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# 检查目录：仅运行不依赖外部服务的测试
TEST_DIRS = ["tests/test_unit", "tests/test_functional"]

# 颜色输出
RED = "\033[91m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
BOLD = "\033[1m"
RESET = "\033[0m"


def flush() -> None:
    """确保所有输出立即显示。"""
    sys.stdout.flush()
    sys.stderr.flush()


def print_header(msg: str) -> None:
    print(f"\n{BOLD}{'=' * 60}")
    print(f"  {msg}")
    print(f"{'=' * 60}{RESET}\n")
    flush()


def print_result(passed: bool, msg: str) -> None:
    color = GREEN if passed else RED
    symbol = "[PASS]" if passed else "[FAIL]"
    print(f"{color}{BOLD}{symbol} {msg}{RESET}")
    flush()


def print_warn(msg: str) -> None:
    print(f"{YELLOW}[WARN] {msg}{RESET}")
    flush()


def run_ruff(fix: bool = False) -> bool:
    """运行 ruff 代码检查，返回是否通过。如果 ruff 未安装则跳过。"""
    print_header("Step 1/2: Ruff 代码检查")

    # 检查 ruff 是否可用
    ruff_module = None
    check = subprocess.run(
        [sys.executable, "-m", "ruff", "--version"],
        capture_output=True,
    )
    if check.returncode == 0:
        ruff_module = True
    elif shutil.which("ruff"):
        ruff_module = "cli"

    if ruff_module is None:
        print_warn("ruff 未安装，跳过代码检查 (pip install ruff)")
        return True

    if ruff_module == "cli":
        cmd = ["ruff", "check", "app/", "scripts/"]
    else:
        cmd = [sys.executable, "-m", "ruff", "check", "app/", "scripts/"]

    if fix:
        cmd.append("--fix")

    result = subprocess.run(cmd, cwd=PROJECT_ROOT)
    flush()
    passed = result.returncode == 0
    print_result(passed, "Ruff 检查通过" if passed else "Ruff 检查发现问题，请修复后重试")
    return passed


def run_pytest() -> bool:
    """运行单元测试和功能测试，返回是否通过。"""
    print_header("Step 2/2: Pytest 单元/功能测试")
    cmd = [sys.executable, "-m", "pytest", *TEST_DIRS, "--tb=short", "-q"]
    result = subprocess.run(cmd, cwd=PROJECT_ROOT)
    flush()
    passed = result.returncode == 0
    print_result(passed, "Pytest 测试全部通过" if passed else "存在失败的测试，请修复后重试")
    return passed


def main() -> int:
    fix = "--fix" in sys.argv
    print(f"{BOLD}[Quality Check] 本地质量检查{RESET}")
    print(f"项目目录: {PROJECT_ROOT}")
    flush()

    results = {}

    # Step 1: Ruff
    results["ruff"] = run_ruff(fix=fix)

    # Step 2: Pytest
    results["pytest"] = run_pytest()

    # 汇总
    print_header("检查结果汇总")
    all_passed = True
    for name, passed in results.items():
        print_result(passed, name.upper())
        if not passed:
            all_passed = False

    if all_passed:
        print(f"\n{GREEN}{BOLD}[PASS] 所有检查通过，可以安全推送代码{RESET}\n")
        return 0
    else:
        print(f"\n{RED}{BOLD}[FAIL] 质量检查未通过，请修复问题后再推送{RESET}")
        print(f"{YELLOW}  提示: 如需紧急推送，可使用 git push --no-verify 跳过检查{RESET}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
