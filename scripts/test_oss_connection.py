"""
阿里云 OSS 连接测试脚本

用于本地验证 OSS 连通性、上传、下载、签名 URL 等功能。
所有操作打印详细的连接信息，便于排查网络/认证问题。

使用方式:
    # 检测连通性 (不读写文件)
    python scripts/test_oss_connection.py --action ping

    # 上传测试文件
    python scripts/test_oss_connection.py --action upload --file <本地文件路径>

    # 下载测试文件
    python scripts/test_oss_connection.py --action download --key <oss_key>

    # 生成签名 URL
    python scripts/test_oss_connection.py --action sign --key <oss_key>

    # 完整测试 (上传 + 下载 + 签名URL + 清理)
    python scripts/test_oss_connection.py --action all --file <本地文件路径>

    # 显示当前 OSS 配置 (脱敏)
    python scripts/test_oss_connection.py --action info
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def print_header(title: str):
    """打印分隔标题"""
    print(f"\n{'=' * 60}")
    print(f"  {title}")
    print(f"{'=' * 60}")


def print_conn_info(oss_manager):
    """打印 OSS 连接信息"""
    print(f"  Endpoint : {oss_manager._endpoint}")
    print(f"  Bucket   : {oss_manager._bucket_name}")
    print(f"  AK ID    : {oss_manager._ak_id}")
    print()


def action_info():
    """显示当前 OSS 配置信息"""
    from app.core.config import get_settings

    settings = get_settings()
    print_header("当前 OSS 配置")
    print(f"  Endpoint   : {settings.oss_endpoint}")
    print(f"  Bucket     : {settings.oss_bucket_name}")
    print(f"  AK ID      : {settings.aliyun_ak_id}")
    print(f"  AK Secret  : {'(已配置)' if settings.aliyun_ak_secret else '(未配置!)'}")
    print()

    # 检查配置完整性
    issues = []
    if not settings.oss_endpoint:
        issues.append("  [!] oss_endpoint 为空")
    if not settings.oss_bucket_name:
        issues.append("  [!] oss_bucket_name 为空")
    if not settings.aliyun_ak_id:
        issues.append("  [!] aliyun_ak_id 为空")
    if not settings.aliyun_ak_secret:
        issues.append("  [!] aliyun_ak_secret 为空")

    if issues:
        print("  配置问题:")
        for issue in issues:
            print(issue)
    else:
        print("  [OK] 所有配置项已填写")
    print()


def action_ping():
    """检测 OSS 连通性"""
    from app.infrastructure.storage.oss_manager import OSSManager

    print_header("OSS 连通性检测")
    oss = OSSManager()
    print_conn_info(oss)

    start = time.time()
    result = oss.check_connectivity()
    elapsed = time.time() - start

    if result["ok"]:
        print(f"  [OK] {result['message']}")
    else:
        print(f"  [FAIL] {result['message']}")
        print(f"\n  排查建议:")
        print(f"    1. 检查 endpoint 是否正确 (当前: {oss._endpoint})")
        print(f"    2. 检查 AK/SK 是否有效")
        print(f"    3. 检查网络是否能访问 OSS (ping / curl endpoint)")
        print(f"    4. 检查 Bucket 名称是否正确 (当前: {oss._bucket_name})")

    print(f"\n  耗时: {elapsed:.3f}s")
    print()
    return result["ok"]


def action_upload(file_path: str):
    """上传测试文件到 OSS"""
    from app.infrastructure.storage.oss_manager import OSSManager

    print_header("OSS 上传测试")
    print(f"  本地文件: {file_path}")

    if not Path(file_path).exists():
        print(f"  [FAIL] 文件不存在: {file_path}")
        return False

    file_size = Path(file_path).stat().st_size
    print(f"  文件大小: {file_size:,} bytes")

    oss = OSSManager()
    print_conn_info(oss)

    oss_key = f"test/connection_test/{Path(file_path).name}"
    print(f"  目标 Key: {oss_key}")

    start = time.time()
    try:
        result = oss.upload(file_path, oss_key)
        elapsed = time.time() - start
        print(f"\n  [OK] 上传成功: {result}")
        print(f"  耗时: {elapsed:.3f}s")
        print(f"  速度: {file_size / elapsed / 1024:.1f} KB/s" if elapsed > 0 else "")
        print()
        return True
    except Exception as e:
        elapsed = time.time() - start
        print(f"\n  [FAIL] 上传失败 ({elapsed:.3f}s)")
        print(f"  错误类型: {type(e).__name__}")
        print(f"  错误信息: {e}")
        if hasattr(e, "detail") and e.detail:
            print(f"  详细信息: {e.detail}")
        print()
        return False


def action_download(oss_key: str):
    """从 OSS 下载测试文件"""
    from app.infrastructure.storage.oss_manager import OSSManager

    print_header("OSS 下载测试")
    print(f"  OSS Key: {oss_key}")

    oss = OSSManager()
    print_conn_info(oss)

    local_path = f"/tmp/oss_download_test_{int(time.time())}"
    print(f"  保存到: {local_path}")

    start = time.time()
    try:
        result = oss.download(oss_key, local_path)
        elapsed = time.time() - start
        file_size = Path(result).stat().st_size
        print(f"\n  [OK] 下载成功: {result}")
        print(f"  文件大小: {file_size:,} bytes")
        print(f"  耗时: {elapsed:.3f}s")

        # 清理下载的文件
        Path(result).unlink(missing_ok=True)
        print(f"  已清理临时文件")
        print()
        return True
    except Exception as e:
        elapsed = time.time() - start
        print(f"\n  [FAIL] 下载失败 ({elapsed:.3f}s)")
        print(f"  错误类型: {type(e).__name__}")
        print(f"  错误信息: {e}")
        if hasattr(e, "detail") and e.detail:
            print(f"  详细信息: {e.detail}")
        print()
        return False


def action_sign(oss_key: str):
    """生成签名 URL"""
    from app.infrastructure.storage.oss_manager import OSSManager

    print_header("OSS 签名 URL 测试")
    print(f"  OSS Key: {oss_key}")

    oss = OSSManager()
    print_conn_info(oss)

    start = time.time()
    try:
        url = oss.generate_signed_url(oss_key, expires=3600)
        elapsed = time.time() - start
        print(f"\n  [OK] 签名 URL 生成成功 ({elapsed:.3f}s)")
        print(f"  URL: {url[:120]}...")
        print(f"  有效期: 3600 秒")
        print()
        return True
    except Exception as e:
        elapsed = time.time() - start
        print(f"\n  [FAIL] 签名 URL 生成失败 ({elapsed:.3f}s)")
        print(f"  错误类型: {type(e).__name__}")
        print(f"  错误信息: {e}")
        if hasattr(e, "detail") and e.detail:
            print(f"  详细信息: {e.detail}")
        print()
        return False


def action_all(file_path: str):
    """完整测试: 上传 → 下载 → 签名URL → 清理"""
    from app.infrastructure.storage.oss_manager import OSSManager

    print_header("OSS 完整功能测试")
    oss = OSSManager()
    print_conn_info(oss)

    results = {}

    # 1. 连通性检测
    print("  [1/4] 连通性检测...")
    conn = oss.check_connectivity()
    results["ping"] = conn["ok"]
    print(f"    {'[OK]' if conn['ok'] else '[FAIL]'} {conn['message']}")

    if not conn["ok"]:
        print("\n  连通性检测失败，跳过后续测试")
        return False

    # 准备测试文件
    if not file_path or not Path(file_path).exists():
        # 创建临时测试文件
        test_file = Path("/tmp/oss_test_upload.txt")
        test_file.write_text(f"OSS connection test - {time.strftime('%Y-%m-%d %H:%M:%S')}")
        file_path = str(test_file)
        print(f"\n  使用自动生成的测试文件: {file_path}")

    oss_key = f"test/connection_test/{int(time.time())}_{Path(file_path).name}"

    # 2. 上传测试
    print(f"\n  [2/4] 上传测试 (key={oss_key})...")
    try:
        start = time.time()
        oss.upload(file_path, oss_key)
        elapsed = time.time() - start
        results["upload"] = True
        print(f"    [OK] 上传成功 ({elapsed:.3f}s)")
    except Exception as e:
        results["upload"] = False
        print(f"    [FAIL] {e}")

    # 3. 下载测试
    if results.get("upload"):
        print(f"\n  [3/4] 下载测试...")
        try:
            local_dl = f"/tmp/oss_test_download_{int(time.time())}"
            start = time.time()
            oss.download(oss_key, local_dl)
            elapsed = time.time() - start
            results["download"] = True
            print(f"    [OK] 下载成功 ({elapsed:.3f}s)")

            # 校验内容
            orig = Path(file_path).read_bytes()
            dl = Path(local_dl).read_bytes()
            if orig == dl:
                print(f"    [OK] 文件内容校验一致 ({len(orig)} bytes)")
            else:
                print(f"    [WARN] 文件内容不一致! 原始={len(orig)}B, 下载={len(dl)}B")
            Path(local_dl).unlink(missing_ok=True)
        except Exception as e:
            results["download"] = False
            print(f"    [FAIL] {e}")
    else:
        print(f"\n  [3/4] 下载测试... 跳过 (上传失败)")
        results["download"] = False

    # 4. 签名 URL
    if results.get("upload"):
        print(f"\n  [4/4] 签名 URL 测试...")
        try:
            start = time.time()
            url = oss.generate_signed_url(oss_key, expires=60)
            elapsed = time.time() - start
            results["sign"] = True
            print(f"    [OK] 签名 URL: {url[:100]}... ({elapsed:.3f}s)")
        except Exception as e:
            results["sign"] = False
            print(f"    [FAIL] {e}")
    else:
        print(f"\n  [4/4] 签名 URL 测试... 跳过 (上传失败)")
        results["sign"] = False

    # 清理: 删除测试文件
    if results.get("upload"):
        try:
            oss._bucket.delete_object(oss_key)
            print(f"\n  已清理 OSS 测试文件: {oss_key}")
        except Exception:
            print(f"\n  [WARN] 清理 OSS 测试文件失败: {oss_key}")

    # 汇总
    print(f"\n{'─' * 60}")
    print(f"  测试结果汇总:")
    for name, ok in results.items():
        label = {"ping": "连通性", "upload": "上传", "download": "下载", "sign": "签名URL"}
        print(f"    {label.get(name, name): <8}: {'[OK]' if ok else '[FAIL]'}")

    all_ok = all(results.values())
    print(f"\n  总结: {'全部通过' if all_ok else '存在失败项'}")
    print()
    return all_ok


def main():
    parser = argparse.ArgumentParser(description="阿里云 OSS 连接测试工具")
    parser.add_argument(
        "--action",
        choices=["info", "ping", "upload", "download", "sign", "all"],
        default="ping",
        help="测试动作 (默认: ping)",
    )
    parser.add_argument("--file", help="上传测试的本地文件路径")
    parser.add_argument("--key", help="下载/签名的 OSS Key")

    args = parser.parse_args()

    print(f"\n  OSS 连接测试工具 - {time.strftime('%Y-%m-%d %H:%M:%S')}")

    if args.action == "info":
        action_info()
    elif args.action == "ping":
        success = action_ping()
        sys.exit(0 if success else 1)
    elif args.action == "upload":
        if not args.file:
            print("  [!] 请指定 --file 参数")
            sys.exit(1)
        success = action_upload(args.file)
        sys.exit(0 if success else 1)
    elif args.action == "download":
        if not args.key:
            print("  [!] 请指定 --key 参数")
            sys.exit(1)
        success = action_download(args.key)
        sys.exit(0 if success else 1)
    elif args.action == "sign":
        if not args.key:
            print("  [!] 请指定 --key 参数")
            sys.exit(1)
        success = action_sign(args.key)
        sys.exit(0 if success else 1)
    elif args.action == "all":
        success = action_all(args.file)
        sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
