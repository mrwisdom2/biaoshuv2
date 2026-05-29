"""
全局策略上下文模块

定义系统的单向数据流载体 ReviewContext。
API 或 Worker 接收到请求后，必须通过 ReviewContextFactory 生成此对象，
向下游透传。全管线只读，不可修改。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional

from app.core.config import BASE_DIR


class StrategyType(str, Enum):
    """
    判决策略类型枚举

    对应 engines/judgment/strategies.py 中的具体策略实现。
    """

    # V1 技术评审（核增/非核增双轨制）
    TECH = "tech"

    # V2 商务/合同评审（自动化评审引擎）
    BIZ = "biz"


@dataclass(frozen=True)
class ReviewContext:
    """
    全局不可变策略上下文

    整个评审管线中只读透传，任何引擎禁止修改其字段。
    """

    # ── 身份元数据 ──────────────────────────────────────────
    tenant_id: str  # 租户ID (如 "default", "v2")
    lib_type: str  # 原始库类型 (如 "technical", "business")

    # ── 资源配置 ────────────────────────────────────────────
    db_table: str  # 目标 MySQL 表名 (如 "standard_rule", "standard_rule_v2")
    qdrant_collection: str  # Qdrant 向量集合名
    bm25_index_key: str  # BM25 索引键
    stopwords_path: str  # 停用词表文件路径

    # ── 策略配置 ────────────────────────────────────────────
    strategy_type: StrategyType  # 对应的判定策略类型


# ────────────────────────────────────────────────────────────────
# 路由映射表 — 从 lib_type 到 tenant_id 的映射
# 所有租户路由逻辑集中在此，禁止散落在其他模块
# ────────────────────────────────────────────────────────────────

TYPE_TO_TENANT_MAP: dict[str, str] = {
    "technical": "default",  # 技术评审 → 默认租户
    "v2_technical": "default",  # V2 技术评审 → 默认租户
    "zhaobiaoqian": "default",  # 招标前 → V1 技术评审
    "business": "v2",  # 商务评审 → V2 租户
    "v2_business": "v2",  # V2 商务评审 → V2 租户
    "contract": "v2",  # 合同评审 → V2 租户
    "zhaobiaohou": "v2",  # 招标后 → V2 商务评审
}

# tenant_id → 策略类型映射
TENANT_TO_STRATEGY_MAP: dict[str, StrategyType] = {
    "default": StrategyType.TECH,
    "v2": StrategyType.BIZ,
}

# tenant_id → 资源前缀映射 (防碰撞)
TENANT_RESOURCE_MAP: dict[str, dict] = {
    "default": {
        "db_table": "standard_rule",
        "qdrant_suffix": "tech",
        "bm25_key": "tech",
        "stopwords_file": "hit_stopwords.txt",
    },
    "v2": {
        "db_table": "standard_rule_v2",
        "qdrant_suffix": "biz",
        "bm25_key": "biz",
        "stopwords_file": "hit_stopwords_v2.txt",
    },
}


class ReviewContextFactory:
    """
    ReviewContext 工厂类

    收拢所有租户映射、前缀防碰撞、默认值推导等脏逻辑。
    下游引擎通过 ReviewContext 获取资源路径，不需要知道映射细节。
    """

    def __init__(self, qdrant_collection_prefix: str = "rules_"):
        self._prefix = qdrant_collection_prefix

    def create(
        self,
        lib_type: str,
        explicit_tenant_id: Optional[str] = None,
    ) -> ReviewContext:
        """
        根据 lib_type 创建 ReviewContext

        Args:
            lib_type: 规则库类型 (如 "technical", "business", "contract")
            explicit_tenant_id: 显式指定租户ID (优先于映射表)

        Returns:
            不可变的 ReviewContext 实例

        Raises:
            ValueError: 未知的 lib_type
        """
        # 1. 确定 tenant_id
        if explicit_tenant_id:
            tenant_id = explicit_tenant_id
        else:
            tenant_id = TYPE_TO_TENANT_MAP.get(lib_type)
            if tenant_id is None:
                raise ValueError(
                    f"未知的 lib_type: '{lib_type}'。"
                    f"合法值: {list(TYPE_TO_TENANT_MAP.keys())}"
                )

        # 2. 确定策略类型
        strategy_type = TENANT_TO_STRATEGY_MAP.get(tenant_id)
        if strategy_type is None:
            raise ValueError(
                f"未知的 tenant_id: '{tenant_id}'。"
                f"合法值: {list(TENANT_TO_STRATEGY_MAP.keys())}"
            )

        # 3. 确定资源配置
        resource = TENANT_RESOURCE_MAP.get(tenant_id)
        if resource is None:
            raise ValueError(
                f"未配置 tenant_id '{tenant_id}' 的资源映射"
            )

        # 4. 组装 stopwords 路径
        stopwords_path = str(
            BASE_DIR / "resources" / resource["stopwords_file"]
        )

        # 5. 组装 Qdrant collection 名 (带前缀防碰撞)
        qdrant_collection = f"{self._prefix}{resource['qdrant_suffix']}"

        return ReviewContext(
            tenant_id=tenant_id,
            lib_type=lib_type,
            db_table=resource["db_table"],
            qdrant_collection=qdrant_collection,
            bm25_index_key=resource["bm25_key"],
            stopwords_path=stopwords_path,
            strategy_type=strategy_type,
        )
