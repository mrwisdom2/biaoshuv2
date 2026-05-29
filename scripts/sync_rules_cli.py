"""
命令行版规则同步脚本 (不依赖 API 服务)

直接从 MySQL 读取规则 → 写入 Qdrant + BM25。
适合在部署时首次初始化索引使用。

使用方式:
    # 同步 V1 技术评审规则
    python scripts/sync_rules_cli.py --type technical

    # 同步 V2 商务评审规则
    python scripts/sync_rules_cli.py --type business

    # 同步所有类型
    python scripts/sync_rules_cli.py --type all
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.context import ReviewContextFactory
from app.core.logger import logger
from app.infrastructure.db.dao import RuleDAO
from app.infrastructure.index.bm25_manager import BM25Manager
from app.infrastructure.vector.qdrant_client import QdrantVectorStore


ALL_TYPES = ["technical", "business"]


def sync_one(lib_type: str) -> dict:
    """同步单个规则库"""
    factory = ReviewContextFactory()
    context = factory.create(lib_type)

    print(f"\n{'='*60}")
    print(f"同步规则库: {lib_type}")
    print(f"  MySQL 表: {context.db_table}")
    print(f"  Qdrant Collection: {context.qdrant_collection}")
    print(f"  BM25 索引: {context.bm25_index_key}")
    print(f"  停用词表: {context.stopwords_path}")
    print(f"{'='*60}")

    start = time.time()

    # 1. 从 MySQL 读取
    rules = RuleDAO.get_all_rules(context.db_table)
    print(f"[1/3] MySQL 读取: {len(rules)} 条规则 ({time.time()-start:.1f}s)")

    if not rules:
        print("规则表为空，跳过")
        return {"lib_type": lib_type, "rule_count": 0}

    # 2. 同步到 Qdrant
    t2 = time.time()
    try:
        vector_store = QdrantVectorStore()
        qdrant_count = vector_store.sync_rules(context.qdrant_collection, rules)
        print(f"[2/3] Qdrant 写入: {qdrant_count} 条 ({time.time()-t2:.1f}s)")
    except Exception as e:
        print(f"[2/3] Qdrant 写入失败: {e}")
        qdrant_count = 0

    # 3. 同步到 BM25
    t3 = time.time()
    try:
        bm25 = BM25Manager()
        bm25_count = bm25.full_sync(
            context.bm25_index_key,
            rules,
            context.stopwords_path,
        )
        print(f"[3/3] BM25 同步: {bm25_count} 条 ({time.time()-t3:.1f}s)")
    except Exception as e:
        print(f"[3/3] BM25 同步失败: {e}")
        bm25_count = 0

    elapsed = time.time() - start
    print(f"\n完成: {lib_type}, 总耗时 {elapsed:.1f}s")

    return {
        "lib_type": lib_type,
        "rule_count": len(rules),
        "qdrant_count": qdrant_count,
        "bm25_count": bm25_count,
    }


def main():
    parser = argparse.ArgumentParser(description="规则同步 CLI")
    parser.add_argument(
        "--type",
        choices=ALL_TYPES + ["all"],
        default="all",
        help="要同步的规则库类型",
    )
    args = parser.parse_args()

    types = ALL_TYPES if args.type == "all" else [args.type]

    results = []
    for t in types:
        result = sync_one(t)
        results.append(result)

    # 汇总
    print(f"\n{'='*60}")
    print("同步汇总:")
    for r in results:
        print(
            f"  {r['lib_type']}: "
            f"MySQL={r.get('rule_count', 0)}, "
            f"Qdrant={r.get('qdrant_count', 0)}, "
            f"BM25={r.get('bm25_count', 0)}"
        )


if __name__ == "__main__":
    main()
