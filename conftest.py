"""
根级 conftest.py — 在 pytest 最早期阶段修复 Windows/Python3.14 兼容性问题
"""
import importlib.metadata
import sys

# ── Fix 1: PathDistribution.read_text 编码容错 ─────────────
_orig_read_text = importlib.metadata.PathDistribution.read_text

def _safe_read_text(self, filename):
    try:
        return _orig_read_text(self, filename)
    except (UnicodeDecodeError, ValueError):
        return self._path.joinpath(filename).read_text(encoding="latin-1")

importlib.metadata.PathDistribution.read_text = _safe_read_text

# ── Fix 2: packages_distributions 容错 (Python 3.14) ──────
_orig_packages_distributions = importlib.metadata.packages_distributions

def _safe_packages_distributions():
    try:
        return _orig_packages_distributions()
    except (ValueError, UnicodeDecodeError):
        # 回退: 逐个 dist 安全解析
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

# ── Fix 3: pathlib.Path.read_text 全局编码容错 ─────────────
# 修复 Windows 环境下部分包元数据文件 (如 jaraco/text/Lorem ipsum.txt) 非 UTF-8 的问题
import pathlib

_orig_pathlib_read = pathlib.Path.read_text

def _safe_pathlib_read(self, encoding=None, errors=None):
    try:
        return _orig_pathlib_read(self, encoding=encoding, errors=errors)
    except UnicodeDecodeError:
        return _orig_pathlib_read(self, encoding='latin-1', errors=errors)

pathlib.Path.read_text = _safe_pathlib_read
