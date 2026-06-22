#!/usr/bin/env bash
# ============================================================
# 智能化标书评审系统 V2.0 - 镜像构建推送脚本
# ============================================================
# 用法: bash scripts/deploy.sh
# ============================================================
set -euo pipefail

# ── 启用 BuildKit (缓存挂载等多阶段构建优化) ──────────────
export DOCKER_BUILDKIT=1

REGISTRY="10.1.26.200:31500"
PROJECT="bidding-review"
SERVICES=("api" "worker")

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
    os=$(uname -s)
    [[ "$os" =~ MINGW|MSYS|CYGWIN ]]
}

# ── 前置检查: WSL2 内存限制 (仅 Windows) ──────────────────
if is_windows; then
    info "检查 WSL2 内存限制配置..."
    wslconfig="$USERPROFILE/.wslconfig"
    if [[ ! -f "$wslconfig" ]] || ! grep -q "memory=" "$wslconfig" 2>/dev/null; then
        warn "未检测到 WSL2 内存限制配置"
        warn "16GB 内存的机器上，Docker 构建可能因 WSL2 默认占用 50% 内存导致 OOM"
        echo ""
        echo "  建议运行以下脚本配置 WSL2 内存上限:"
        echo ""
        echo "    bash scripts/setup-wsl2-memory.sh"
        echo ""
        echo "  配置后重启 Docker Desktop 再继续"
        echo ""
        read -p "  是否跳过此检查继续构建? (y/N): " skip
        if [[ "$skip" != "y" && "$skip" != "Y" ]]; then
            info "已取消，请先配置 WSL2 内存限制"
            exit 0
        fi
    else
        info "WSL2 内存限制已配置 ✓"
    fi
fi

# ── 前置检查: insecure-registries ───────────────────────────
info "检查 Docker insecure-registries 配置..."

if ! docker info 2>/dev/null | grep -q "${REGISTRY}"; then
    error "Docker daemon 未配置 insecure-registries: ${REGISTRY}"
    echo ""
    echo "内网仓库使用 HTTP 协议，需要配置 Docker 信任该仓库。"
    echo ""

    if is_windows; then
        echo "方式一 (推荐): Docker Desktop GUI"
        echo ""
        echo "  1. 打开 Docker Desktop"
        echo "  2. Settings → Docker Engine"
        echo "  3. 在 JSON 配置中添加:"
        echo ""
        echo "     \"insecure-registries\": [\"${REGISTRY}\"]"
        echo ""
        echo "  4. 点击 Apply & Restart"
        echo ""
        echo "方式二: 编辑 daemon.json"
        echo ""
        echo "  1. 编辑 %USERPROFILE%\\.docker\\daemon.json"
        echo "  2. 添加以下内容:"
        echo ""
        echo "     {"
        echo "       \"insecure-registries\": [\"${REGISTRY}\"]"
        echo "     }"
        echo ""
        echo "  3. 重启 Docker Desktop"
    else
        echo "  1. 编辑 /etc/docker/daemon.json，添加以下内容："
        echo ""
        echo "     {"
        echo "       \"insecure-registries\": [\"${REGISTRY}\"]"
        echo "     }"
        echo ""
        echo "  2. 重启 Docker 服务："
        echo ""
        echo "     sudo systemctl restart docker"
    fi
    echo ""
    echo "  3. 重新运行本脚本："
    echo ""
    echo "     bash scripts/deploy.sh"
    echo ""
    exit 1
fi

info "insecure-registries 已配置 ✓"

# ── 前置检查: crane ─────────────────────────────────────────
if ! command -v crane &>/dev/null; then
    error "未安装 crane 工具"
    echo ""
    echo "  安装方式: https://github.com/google/go-containerregistry/releases"
    echo ""
    exit 1
fi
info "crane $(crane version) ✓"

# ── 构建并推送 (crane 流式上传，避免 docker push 内存溢出) ──
info "开始构建并推送镜像..."

TMPDIR="${TMPDIR:-/tmp}"

for service in "${SERVICES[@]}"; do
    image="${REGISTRY}/${PROJECT}/${service}:latest"
    tarball="${TMPDIR}/${PROJECT}-${service}.tar"

    # 构建
    info "  构建 ${service}..."
    if ! docker build --target "${service}" -t "${image}" .; then
        error "${service} 构建失败"
        exit 1
    fi

    # 导出 tar
    info "  导出 ${service} -> tar..."
    if ! docker save "${image}" -o "${tarball}"; then
        error "${service} 导出失败"
        exit 1
    fi

    # crane 流式推送
    info "  推送 ${service} (crane)..."
    if ! crane push "${tarball}" "${image}" --insecure; then
        error "${service} 推送失败"
        rm -f "${tarball}"
        exit 1
    fi

    # 清理临时文件
    rm -f "${tarball}"
    info "  ${image} ✓"
done

# ── 成功摘要 ────────────────────────────────────────────────
echo ""
echo "============================================"
echo "  推送成功！"
echo "============================================"
echo "  仓库: ${REGISTRY}"
echo "  项目: ${PROJECT}"
echo ""
echo "  已推送镜像:"
for service in "${SERVICES[@]}"; do
    echo "    - ${REGISTRY}/${PROJECT}/${service}:latest"
done
echo ""
echo "  生产服务器部署命令:"
echo "    docker compose pull"
echo "    docker compose up -d"
echo "============================================"
