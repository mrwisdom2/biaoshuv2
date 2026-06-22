"""
测试运行包装器

在导入 pytest 之前修复 Windows/Python 3.14 环境下的编码兼容性问题。

运行方式:
    python run_tests.py                                    # 运行所有测试
    python run_tests.py tests/test_e2e/                    # 运行 E2E 测试
    python run_tests.py tests/test_e2e/test_localfile_review.py -v -s  # 详细输出
"""
import importlib.metadata
import pathlib
import sys


def _apply_fixes():
    """修复 Windows/Python 3.14 环境下多处编码兼容性问题"""

    # Fix 1: importlib.metadata.PathDistribution.read_text 编码容错
    _orig_read_text = importlib.metadata.PathDistribution.read_text

    def _safe_read_text(self, filename):
        try:
            return _orig_read_text(self, filename)
        except (UnicodeDecodeError, ValueError):
            return self._path.joinpath(filename).read_text(encoding="latin-1")

    importlib.metadata.PathDistribution.read_text = _safe_read_text

    # Fix 2: importlib.metadata.packages_distributions 容错
    _orig_pkg_dist = importlib.metadata.packages_distributions

    def _safe_packages_distributions():
        try:
            return _orig_pkg_dist()
        except (ValueError, UnicodeDecodeError):
            result = {}
            for dist in importlib.metadata.distributions():
                try:
                    name = dist.metadata["Name"]
                    if name:
                        for pkg in (dist.read_text("top_level.txt") or "").splitlines():
                            pkg = pkg.strip()
                            if pkg:
                                result.setdefault(pkg, []).append(name)
                except Exception:
                    continue
            return result

    importlib.metadata.packages_distributions = _safe_packages_distributions

    # Fix 3: pathlib.Path.read_text 全局编码容错
    _orig_pathlib_read = pathlib.Path.read_text

    def _safe_pathlib_read(self, encoding=None, errors=None):
        try:
            return _orig_pathlib_read(self, encoding=encoding, errors=errors)
        except UnicodeDecodeError:
            return _orig_pathlib_read(self, encoding="latin-1", errors=errors)

    pathlib.Path.read_text = _safe_pathlib_read


if __name__ == "__main__":
    _apply_fixes()

    import pytest

    # 将命令行参数传递给 pytest (跳过脚本名)
    args = sys.argv[1:]
    if not args:
        args = ["tests/", "-v", "--tb=short"]

    sys.exit(pytest.main(args))
