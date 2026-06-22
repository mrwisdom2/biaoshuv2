#!/usr/bin/env bash
# ============================================================
# WSL2 内存限制配置脚本
# ============================================================
# 用途: 限制 WSL2 最大内存使用，防止 Docker 构建占满系统内存
# 用法: bash scripts/setup-wsl2-memory.sh [内存GB] [交换GB]
# 示例: bash scripts/setup-wsl2-memory.sh 10 4
# ============================================================
set -euo pipefail

# ── 默认配置 ────────────────────────────────────────────────
MEMORY_GB="${1:-10}"
SWAP_GB="${2:-4}"
PROCESSORS="${WSL2_PROCESSORS:-4}"

# ── 颜色输出 ────────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

info()  { echo -e "${GREEN}[INFO]${NC}  $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
error() { echo -e "${RED}[ERROR]${NC} $*"; }

# ── 平台检测 ────────────────────────────────────────────────
is_windows() {
    local os
    os=$(uname -s 2>/dev/null || echo "unknown")
    [[ "$os" =~ MINGW|MSYS|CYGWIN ]]
}

if ! is_windows; then
    warn "此脚本仅用于 Windows 环境 (Git Bash / MSYS2 / Cygwin)"
    warn "当前系统: $(uname -s)"
    info "Linux 下 Docker 不使用 WSL2，无需此配置"
    exit 0
fi

# ── 配置文件路径 ────────────────────────────────────────────
WSLCONFIG="$USERPROFILE/.wslconfig"

# ── 幂等性检查 ──────────────────────────────────────────────
if [[ -f "$WSLCONFIG" ]]; then
    warn "已存在 WSL2 配置文件: $WSLCONFIG"
    echo ""
    echo "当前配置内容:"
    echo "────────────────────────────────────"
    cat "$WSLCONFIG"
    echo "────────────────────────────────────"
    echo ""

    if grep -q "memory=" "$WSLCONFIG" 2>/dev/null; then
        info "已配置 memory 限制，跳过自动生成"
        info "如需修改，请手动编辑: $WSLCONFIG"
        echo ""
        info "配置完成后，请重启 Docker Desktop 使配置生效"
        exit 0
    else
        warn "现有配置缺少 memory 设置"
        read -p "是否追加 WSL2 内存限制配置? (y/N): " confirm
        if [[ "$confirm" != "y" && "$confirm" != "Y" ]]; then
            info "已取消，请手动配置"
            exit 0
        fi
        # 追加模式
        echo "" >> "$WSLCONFIG"
        echo "[wsl2]" >> "$WSLCONFIG"
        echo "memory=${MEMORY_GB}GB" >> "$WSLCONFIG"
        echo "swap=${SWAP_GB}GB" >> "$WSLCONFIG"
        echo "processors=${PROCESSORS}" >> "$WSLCONFIG"
        info "已追加 WSL2 配置到: $WSLCONFIG"
    fi
else
    # 创建新配置
    cat > "$WSLCONFIG" << EOF
[wsl2]
memory=${MEMORY_GB}GB
swap=${SWAP_GB}GB
processors=${PROCESSORS}
EOF
    info "已创建 WSL2 配置文件: $WSLCONFIG"
fi

# ── 显示最终配置 ────────────────────────────────────────────
echo ""
echo "────────────────────────────────────"
cat "$WSLCONFIG"
echo "────────────────────────────────────"
echo ""

# ── 提示重启 ────────────────────────────────────────────────
info "配置完成！请执行以下步骤使配置生效:"
echo ""
echo "  1. 关闭 Docker Desktop"
echo "  2. 在 PowerShell 中执行: wsl --shutdown"
echo "  3. 重新启动 Docker Desktop"
echo ""
info "重启后 WSL2 最大内存限制为 ${MEMORY_GB}GB，交换空间 ${SWAP_GB}GB"
