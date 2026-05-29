"""
Qdrant 状态检查脚本

查看 Qdrant Server 中所有 Collection 的状态和统计数据。

使用方式:
    python scripts/check_qdrant.py

    # 查看某个 Collection 的样本数据
    python scripts/check_qdrant.py --collection rules_biz --sample 5
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings
from app.core.logger import logger


def list_collections():
    """列出所有 Collection"""
    from qdrant_client import QdrantClient

    settings = get_settings()
    client = QdrantClient(
        host=settings.qdrant_host,
        port=settings.qdrant_port,
    )

    collections = client.get_collections().collections

    print(f"Qdrant Server: {settings.qdrant_host}:{settings.qdrant_port}")
    print(f"Collection 数量: {len(collections)}\n")

    for c in collections:
        info = client.get_collection(c.name)
        print(f"  [{c.name}]")
        print(f"    向量维度: {info.config.params.vectors.size}")
        print(f"    距离度量: {info.config.params.vectors.distance}")
        print(f"    点数: {info.points_count}")
        print(f"    状态: {info.status}")
        print()


def sample_collection(name: str, n: int = 5):
    """查看 Collection 中的样本数据"""
    from qdrant_client import QdrantClient

    settings = get_settings()
    client = QdrantClient(
        host=settings.qdrant_host,
        port=settings.qdrant_port,
    )

    # 滚动获取前 N 条
    results, _ = client.scroll(
        collection_name=name,
        limit=n,
        with_payload=True,
        with_vectors=False,
    )

    print(f"Collection [{name}] 样本数据 (前 {n} 条):\n")

    for i, point in enumerate(results, 1):
        print(f"--- 样本 {i} (id={point.id}) ---")
        payload = point.payload or {}
        for key, value in payload.items():
            val_str = str(value)
            if len(val_str) > 100:
                val_str = val_str[:100] + "..."
            print(f"  {key}: {val_str}")
        print()


def main():
    parser = argparse.ArgumentParser(description="Qdrant 状态检查")
    parser.add_argument("--collection", help="查看指定 Collection 的样本")
    parser.add_argument("--sample", type=int, default=5, help="样本数量")
    args = parser.parse_args()

    try:
        if args.collection:
            sample_collection(args.collection, args.sample)
        else:
            list_collections()
    except Exception as e:
        print(f"连接 Qdrant 失败: {e}")
        print("请确认 Qdrant Server 已启动: docker-compose up -d qdrant")


if __name__ == "__main__":
    main()
