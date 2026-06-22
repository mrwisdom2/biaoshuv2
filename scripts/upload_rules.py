"""
规则数据上传脚本

从 CSV 文件读取规则数据并导入 MySQL。
支持 V1 (standard_rule) 和 V2 (standard_rule_v2) 两种格式。

CSV 格式:
    V1: rule_content, standard_opinion, keywords, synonyms
    V2: rule_content, standard_opinion, rectification_guidance, category, keywords, synonyms

    注意: CSV 中不含 rule_id，由脚本自动生成 (TECH-001 / BIZ-001 起)。

使用方式:
    # 导入 V1 技术评审规则
    python scripts/upload_rules.py --type technical --file localfile/standard_rule_202605271612.csv

    # 导入 V2 商务评审规则
    python scripts/upload_rules.py --type business --file localfile/standard_rule_v2_202605271612.csv

    # 导入文档信息
    python scripts/upload_rules.py --type document --file data/documents.csv

    # 指定起始 ID (断点续传)
    python scripts/upload_rules.py --type technical --file data/rules.csv --start-id 500

    # 批量提交 (每 200 条 COMMIT 一次，默认全量一次提交)
    python scripts/upload_rules.py --type technical --file data/rules.csv --batch-size 200
"""

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.logger import logger
from app.infrastructure.db.pool import get_pool


# ── 默认参数 ─────────────────────────────────────────────────

_V1_PREFIX = "TECH"
_V2_PREFIX = "BIZ"
_ID_PAD_WIDTH = 4        # TECH-0001, BIZ-0001
_DEFAULT_BATCH_SIZE = 0  # 0 = 全量一次提交


def _generate_rule_id(prefix: str, index: int, pad: int = _ID_PAD_WIDTH) -> str:
    """生成 rule_id，如 TECH-0001 / BIZ-0123"""
    return f"{prefix}-{str(index).zfill(pad)}"


def _clean(value: str) -> str:
    """清理字段值：None → 空字符串，strip 两端空白"""
    if value is None:
        return ""
    return value.strip()


def import_v1_rules(
    csv_path: str,
    start_id: int = 1,
    batch_size: int = _DEFAULT_BATCH_SIZE,
) -> int:
    """
    导入 V1 技术评审规则到 standard_rule 表

    CSV 列 (必须包含表头):
        rule_content, standard_opinion, keywords, synonyms

    rule_id 由脚本自动生成: TECH-0001, TECH-0002, ...
    rectification_guidance 和 category 写入空字符串 (V1 实际数据中恒为空)。

    Args:
        csv_path: CSV 文件路径
        start_id: 起始序号 (默认 1)
        batch_size: 批量提交大小 (0 = 全量一次提交)

    Returns:
        导入条数
    """
    pool = get_pool()
    count = 0
    skipped = 0

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)

        # 验证表头
        expected = {"rule_content", "standard_opinion", "keywords", "synonyms"}
        actual = set(reader.fieldnames or [])
        missing = expected - actual
        if missing:
            logger.error("V1 CSV 缺少列: %s (实际列: %s)", missing, reader.fieldnames)
            return 0

        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                for row in reader:
                    rule_content = _clean(row.get("rule_content", ""))
                    standard_opinion = _clean(row.get("standard_opinion", ""))

                    # 跳过空行
                    if not rule_content and not standard_opinion:
                        skipped += 1
                        continue

                    rule_id = _generate_rule_id(_V1_PREFIX, start_id + count)

                    sql = """
                        INSERT INTO standard_rule
                        (rule_id, rule_content, standard_opinion,
                         rectification_guidance, keywords, synonyms, category)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            rule_content = VALUES(rule_content),
                            standard_opinion = VALUES(standard_opinion),
                            keywords = VALUES(keywords),
                            synonyms = VALUES(synonyms)
                    """
                    cursor.execute(sql, (
                        rule_id,
                        rule_content,
                        standard_opinion,
                        "",  # rectification_guidance: V1 恒为空
                        _clean(row.get("keywords", "")),
                        _clean(row.get("synonyms", "")),
                        "",  # category: V1 恒为空
                    ))
                    count += 1

                    # 批量提交
                    if batch_size > 0 and count % batch_size == 0:
                        conn.commit()
                        logger.info("V1 批量提交: %d 条 (累计 %d)", batch_size, count)

            conn.commit()

    logger.info(
        "V1 规则导入完成: %d 条 (跳过 %d 空行), rule_id 范围: %s ~ %s",
        count, skipped,
        _generate_rule_id(_V1_PREFIX, start_id),
        _generate_rule_id(_V1_PREFIX, start_id + count - 1) if count else "N/A",
    )
    return count


def import_v2_rules(
    csv_path: str,
    start_id: int = 1,
    batch_size: int = _DEFAULT_BATCH_SIZE,
) -> int:
    """
    导入 V2 商务评审规则到 standard_rule_v2 表

    CSV 列 (必须包含表头):
        rule_content, standard_opinion, rectification_guidance, category, keywords, synonyms

    rule_id 由脚本自动生成: BIZ-0001, BIZ-0002, ...

    Args:
        csv_path: CSV 文件路径
        start_id: 起始序号 (默认 1)
        batch_size: 批量提交大小 (0 = 全量一次提交)

    Returns:
        导入条数
    """
    pool = get_pool()
    count = 0
    skipped = 0

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)

        # 验证表头
        expected = {"rule_content", "standard_opinion", "keywords", "synonyms"}
        actual = set(reader.fieldnames or [])
        missing = expected - actual
        if missing:
            logger.error("V2 CSV 缺少列: %s (实际列: %s)", missing, reader.fieldnames)
            return 0

        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                for row in reader:
                    rule_content = _clean(row.get("rule_content", ""))
                    standard_opinion = _clean(row.get("standard_opinion", ""))

                    # 跳过空行
                    if not rule_content and not standard_opinion:
                        skipped += 1
                        continue

                    rule_id = _generate_rule_id(_V2_PREFIX, start_id + count)

                    sql = """
                        INSERT INTO standard_rule_v2
                        (rule_id, rule_content, standard_opinion,
                         rectification_guidance, keywords, synonyms, category)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            rule_content = VALUES(rule_content),
                            standard_opinion = VALUES(standard_opinion),
                            rectification_guidance = VALUES(rectification_guidance),
                            keywords = VALUES(keywords),
                            synonyms = VALUES(synonyms),
                            category = VALUES(category)
                    """
                    cursor.execute(sql, (
                        rule_id,
                        rule_content,
                        standard_opinion,
                        _clean(row.get("rectification_guidance", "")),
                        _clean(row.get("keywords", "")),
                        _clean(row.get("synonyms", "")),
                        _clean(row.get("category", "")),
                    ))
                    count += 1

                    # 批量提交
                    if batch_size > 0 and count % batch_size == 0:
                        conn.commit()
                        logger.info("V2 批量提交: %d 条 (累计 %d)", batch_size, count)

            conn.commit()

    logger.info(
        "V2 规则导入完成: %d 条 (跳过 %d 空行), rule_id 范围: %s ~ %s",
        count, skipped,
        _generate_rule_id(_V2_PREFIX, start_id),
        _generate_rule_id(_V2_PREFIX, start_id + count - 1) if count else "N/A",
    )
    return count


def import_documents(csv_path: str) -> int:
    """
    导入文档信息到 document 表

    CSV 列:
        document_id, file_name, oss_key, file_type
    """
    pool = get_pool()
    count = 0

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)

        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                for row in reader:
                    sql = """
                        INSERT INTO document
                        (document_id, file_name, oss_key, file_type)
                        VALUES (%s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            file_name = VALUES(file_name),
                            oss_key = VALUES(oss_key),
                            file_type = VALUES(file_type)
                    """
                    cursor.execute(sql, (
                        _clean(row.get("document_id", "")),
                        _clean(row.get("file_name", "")),
                        _clean(row.get("oss_key", "")),
                        _clean(row.get("file_type", "docx")),
                    ))
                    count += 1

            conn.commit()

    logger.info("文档信息导入完成: %d 条", count)
    return count


def main():
    parser = argparse.ArgumentParser(
        description="规则数据上传脚本",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python scripts/upload_rules.py --type technical --file localfile/standard_rule_202605271612.csv
  python scripts/upload_rules.py --type business --file localfile/standard_rule_v2_202605271612.csv
  python scripts/upload_rules.py --type technical --file data/rules.csv --start-id 500 --batch-size 200
        """,
    )
    parser.add_argument(
        "--type",
        choices=["technical", "business", "document"],
        required=True,
        help="数据类型: technical(V1) / business(V2) / document(文档表)",
    )
    parser.add_argument(
        "--file",
        required=True,
        help="CSV 文件路径",
    )
    parser.add_argument(
        "--start-id",
        type=int,
        default=1,
        help="rule_id 起始序号 (默认 1, 生成 TECH-0001 / BIZ-0001)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=_DEFAULT_BATCH_SIZE,
        help="批量提交大小 (默认 0 = 全量一次提交)",
    )
    args = parser.parse_args()

    if not Path(args.file).exists():
        logger.error("文件不存在: %s", args.file)
        return

    if args.type == "technical":
        import_v1_rules(args.file, start_id=args.start_id, batch_size=args.batch_size)
    elif args.type == "business":
        import_v2_rules(args.file, start_id=args.start_id, batch_size=args.batch_size)
    elif args.type == "document":
        import_documents(args.file)


if __name__ == "__main__":
    main()
