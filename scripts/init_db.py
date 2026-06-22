"""
数据库初始化脚本

执行建表操作。读取 schema.sql 并在 MySQL 中执行。

使用方式:
    python scripts/init_db.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings
from app.core.logger import logger


def main():
    settings = get_settings()
    schema_path = Path(__file__).resolve().parent.parent / "schema.sql"

    if not schema_path.exists():
        logger.error("schema.sql 不存在: %s", schema_path)
        return

    sql = schema_path.read_text(encoding="utf-8")

    # 先移除纯注释行 (以 -- 开头的整行)，再按分号拆分
    lines = sql.splitlines()
    cleaned_lines = [line for line in lines if not line.strip().startswith("--")]
    cleaned_sql = "\n".join(cleaned_lines)

    statements = [s.strip() for s in cleaned_sql.split(";") if s.strip()]

    import pymysql

    conn = pymysql.connect(
        host=settings.db_host,
        port=settings.db_port,
        user=settings.db_user,
        password=settings.db_password,
        database=settings.db_name,
        charset="utf8mb4",
    )

    try:
        with conn.cursor() as cursor:
            for stmt in statements:
                if stmt:
                    cursor.execute(stmt)
                    logger.info("执行: %s...", stmt[:60])
        conn.commit()
        logger.info("=== 建表完成 ===")

        # 验证
        with conn.cursor() as cursor:
            cursor.execute("SHOW TABLES")
            tables = [row[0] for row in cursor.fetchall()]
            logger.info("当前表: %s", tables)

    finally:
        conn.close()


if __name__ == "__main__":
    main()
