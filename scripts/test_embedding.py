"""
Embedding 向量化效果测试脚本

用于验证 sentence-transformers 模型加载和向量化效果。
可以单独运行，不依赖 Qdrant。

使用方式:
    # 测试单文本向量化
    python scripts/test_embedding.py --action encode --text "变压器需要满足IP54防护等级"

    # 测试两个文本的相似度
    python scripts/test_embedding.py --action similarity \
        --text1 "质保期三年" --text2 "质保期不超过三年"

    # 测试从 MySQL 同步到 Qdrant
    python scripts/test_embedding.py --action sync --type business
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.logger import logger


def test_encode(text: str):
    """测试单文本向量化"""
    from app.infrastructure.vector.qdrant_client import QdrantVectorStore

    store = QdrantVectorStore()
    vectors = store.encode([text])

    vec = vectors[0]
    print(f"文本: {text}")
    print(f"向量维度: {len(vec)}")
    print(f"前 10 维: {vec[:10]}")
    print(f"向量模长: {sum(x**2 for x in vec)**0.5:.4f}")


def test_similarity(text1: str, text2: str):
    """测试两个文本的余弦相似度"""
    from app.infrastructure.vector.qdrant_client import QdrantVectorStore

    store = QdrantVectorStore()
    vectors = store.encode([text1, text2])

    v1, v2 = vectors[0], vectors[1]

    # 余弦相似度 (已 normalize，直接点积)
    dot_product = sum(a * b for a, b in zip(v1, v2))

    print(f"文本 1: {text1}")
    print(f"文本 2: {text2}")
    print(f"余弦相似度: {dot_product:.4f}")

    if dot_product > 0.8:
        print("→ 高度相似")
    elif dot_product > 0.5:
        print("→ 中等相似")
    else:
        print("→ 低相似度")


def test_sync(lib_type: str):
    """从 MySQL 同步规则到 Qdrant"""
    from app.core.context import ReviewContextFactory
    from app.infrastructure.db.dao import RuleDAO
    from app.infrastructure.vector.qdrant_client import QdrantVectorStore

    factory = ReviewContextFactory()
    context = factory.create(lib_type)

    print(f"规则表: {context.db_table}")
    print(f"Qdrant Collection: {context.qdrant_collection}")

    rules = RuleDAO.get_all_rules(context.db_table)
    print(f"从 MySQL 读取: {len(rules)} 条规则")

    if not rules:
        print("规则表为空，无法同步")
        return

    store = QdrantVectorStore()
    count = store.sync_rules(context.qdrant_collection, rules)
    print(f"Qdrant 同步完成: {count} 条")


def main():
    parser = argparse.ArgumentParser(description="Embedding 向量化测试脚本")
    parser.add_argument(
        "--action",
        choices=["encode", "similarity", "sync"],
        required=True,
    )
    parser.add_argument("--text", help="单文本 (action=encode)")
    parser.add_argument("--text1", help="文本1 (action=similarity)")
    parser.add_argument("--text2", help="文本2 (action=similarity)")
    parser.add_argument("--type", default="business", help="规则库类型 (action=sync)")
    args = parser.parse_args()

    if args.action == "encode":
        if not args.text:
            print("请提供 --text 参数")
            return
        test_encode(args.text)
    elif args.action == "similarity":
        if not args.text1 or not args.text2:
            print("请提供 --text1 和 --text2 参数")
            return
        test_similarity(args.text1, args.text2)
    elif args.action == "sync":
        test_sync(args.type)


if __name__ == "__main__":
    main()
