"""
BM25 分词效果测试脚本

用于验证 jieba 分词 + 停用词过滤 + BM25 检索的效果。
可以单独运行，不依赖 Qdrant 或 LLM。

使用方式:
    # 测试分词效果
    python scripts/test_bm25.py --action tokenize --text "变压器需要满足IP54防护等级"

    # 从 MySQL 加载规则并测试检索
    python scripts/test_bm25.py --action search --query "质保期不超过三年" --type business

    # 从 MySQL 同步 BM25 索引
    python scripts/test_bm25.py --action sync --type business
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.context import ReviewContextFactory
from app.core.logger import logger
from app.infrastructure.index.bm25_manager import BM25Manager


def test_tokenize(text: str, stopwords_path: str = None):
    """测试分词效果"""
    import jieba

    # 原始分词
    raw_tokens = jieba.lcut(text)
    print(f"原始文本: {text}")
    print(f"原始分词 ({len(raw_tokens)}): {raw_tokens}")

    # 带停用词过滤
    if stopwords_path:
        stopwords = set()
        p = Path(stopwords_path)
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                for line in f:
                    word = line.strip()
                    if word:
                        stopwords.add(word)

        filtered = [t for t in raw_tokens if t.strip() and t.strip() not in stopwords]
        print(f"过滤停用词后 ({len(filtered)}): {filtered}")
        print(f"停用词表大小: {len(stopwords)}")
    else:
        print("(未指定停用词表)")


def test_sync(lib_type: str):
    """从 MySQL 同步 BM25 索引"""
    from app.infrastructure.db.dao import RuleDAO

    factory = ReviewContextFactory()
    context = factory.create(lib_type)

    print(f"规则表: {context.db_table}")
    print(f"BM25 索引键: {context.bm25_index_key}")
    print(f"停用词表: {context.stopwords_path}")

    rules = RuleDAO.get_all_rules(context.db_table)
    print(f"从 MySQL 读取: {len(rules)} 条规则")

    if not rules:
        print("规则表为空，无法同步")
        return

    # 打印前 3 条规则
    for i, rule in enumerate(rules[:3]):
        print(f"\n--- 规则 {i+1} ---")
        print(f"  rule_id: {rule.get('rule_id')}")
        print(f"  rule_content: {rule.get('rule_content', '')[:80]}...")
        print(f"  standard_opinion: {rule.get('standard_opinion', '')[:80]}...")

    bm25 = BM25Manager()
    count = bm25.full_sync(
        context.bm25_index_key,
        rules,
        context.stopwords_path,
    )
    print(f"\nBM25 同步完成: {count} 条")


def test_search(query: str, lib_type: str, top_k: int = 5):
    """测试 BM25 检索"""
    factory = ReviewContextFactory()
    context = factory.create(lib_type)

    bm25 = BM25Manager()

    results = bm25.search(
        query=query,
        index_key=context.bm25_index_key,
        stopwords_path=context.stopwords_path,
        top_k=top_k,
    )

    print(f"查询: {query}")
    print(f"索引: {context.bm25_index_key}")
    print(f"结果 ({len(results)} 条):\n")

    for i, r in enumerate(results, 1):
        payload = r.get("payload", {})
        print(f"#{i} [score={r['bm25_score']:.2f}] rule_id={r['rule_id']}")
        print(f"    content: {payload.get('rule_content', '')[:100]}")
        print(f"    opinion: {payload.get('standard_opinion', '')[:100]}")
        print()


def main():
    parser = argparse.ArgumentParser(description="BM25 分词测试脚本")
    parser.add_argument(
        "--action",
        choices=["tokenize", "sync", "search"],
        required=True,
    )
    parser.add_argument("--text", help="分词测试文本 (action=tokenize)")
    parser.add_argument("--query", help="检索查询 (action=search)")
    parser.add_argument(
        "--type",
        default="business",
        help="规则库类型 (action=sync/search)",
    )
    parser.add_argument("--top-k", type=int, default=5, help="返回结果数")
    parser.add_argument("--stopwords", help="停用词表路径 (可选)")
    args = parser.parse_args()

    if args.action == "tokenize":
        if not args.text:
            print("请提供 --text 参数")
            return
        test_tokenize(args.text, args.stopwords)
    elif args.action == "sync":
        test_sync(args.type)
    elif args.action == "search":
        if not args.query:
            print("请提供 --query 参数")
            return
        test_search(args.query, args.type, args.top_k)


if __name__ == "__main__":
    main()
