"""
V2 规则表字段迁移脚本

将 standard_rule_v2 表的 expected_clause 列重命名为 rectification_guidance，
使 V2 表结构与 V1 表统一。

执行前自动备份 V2 表数据到 standard_rule_v2_backup。

使用方式:
    # 执行迁移 (默认连接本地 .env 配置的数据库)
    python scripts/migrate_v2_fields.py

    # 仅检查当前状态，不执行迁移
    python scripts/migrate_v2_fields.py --dry-run
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.logger import logger
from app.infrastructure.db.pool import get_pool


def check_current_state(pool) -> dict:
    """检查 V2 表当前列状态"""
    with pool.get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute("SHOW COLUMNS FROM standard_rule_v2")
            columns = {row["Field"]: row for row in cursor.fetchall()}

    has_expected_clause = "expected_clause" in columns
    has_rectification_guidance = "rectification_guidance" in columns

    return {
        "has_expected_clause": has_expected_clause,
        "has_rectification_guidance": has_rectification_guidance,
        "columns": list(columns.keys()),
    }


def backup_table(pool) -> int:
    """备份 V2 表数据"""
    with pool.get_connection() as conn:
        with conn.cursor() as cursor:
            # 创建备份表 (如不存在)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS standard_rule_v2_backup
                LIKE standard_rule_v2
            """)
            # 清空备份表 (幂等)
            cursor.execute("TRUNCATE TABLE standard_rule_v2_backup")
            # 复制数据
            cursor.execute("INSERT INTO standard_rule_v2_backup SELECT * FROM standard_rule_v2")
            count = cursor.rowcount
        conn.commit()

    logger.info("V2 表已备份到 standard_rule_v2_backup (%d 条)", count)
    return count


def rename_column(pool) -> None:
    """执行列重命名: expected_clause → rectification_guidance"""
    with pool.get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute("""
                ALTER TABLE standard_rule_v2
                CHANGE COLUMN expected_clause rectification_guidance TEXT
                COMMENT '整改指导 / 期望条款 / 修改建议 (统一字段)'
            """)
        conn.commit()

    logger.info("列重命名完成: expected_clause → rectification_guidance")


def verify_migration(pool) -> bool:
    """验证迁移结果"""
    state = check_current_state(pool)

    if state["has_rectification_guidance"] and not state["has_expected_clause"]:
        logger.info("验证通过: rectification_guidance 列存在, expected_clause 已移除")
        return True
    else:
        logger.error(
            "验证失败: columns=%s, has_expected=%s, has_rectification=%s",
            state["columns"],
            state["has_expected_clause"],
            state["has_rectification_guidance"],
        )
        return False


def main():
    parser = argparse.ArgumentParser(
        description="V2 规则表字段迁移: expected_clause → rectification_guidance",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python scripts/migrate_v2_fields.py             # 执行迁移
  python scripts/migrate_v2_fields.py --dry-run    # 仅检查状态
        """,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅检查当前状态，不执行迁移",
    )
    args = parser.parse_args()

    pool = get_pool()

    # 1. 检查当前状态
    state = check_current_state(pool)
    print(f"\n当前 V2 表列: {state['columns']}")
    print(f"  has expected_clause: {state['has_expected_clause']}")
    print(f"  has rectification_guidance: {state['has_rectification_guidance']}")

    if not state["has_expected_clause"] and state["has_rectification_guidance"]:
        print("\n迁移已完成，无需操作。")
        return

    if not state["has_expected_clause"]:
        print("\n错误: expected_clause 列不存在，无法迁移。")
        return

    if args.dry_run:
        print("\n[dry-run] 需要执行迁移，但未执行 (--dry-run)。")
        return

    # 2. 备份
    print("\n正在备份 V2 表数据...")
    backup_count = backup_table(pool)
    print(f"  备份完成: {backup_count} 条")

    # 3. 重命名列
    print("\n正在重命名列 expected_clause → rectification_guidance...")
    rename_column(pool)
    print("  重命名完成")

    # 4. 验证
    print("\n正在验证迁移结果...")
    if verify_migration(pool):
        print("\n迁移成功!")
    else:
        print("\n迁移验证失败，请检查数据。备份表: standard_rule_v2_backup")


if __name__ == "__main__":
    main()
