"""
pytest 全局 fixtures

运行方式:
    pytest tests/                         # 全部测试
    pytest tests/test_unit/               # 单元测试
    pytest tests/test_functional/         # 功能测试
    pytest tests/test_e2e/                # 全流程测试
    pytest tests/test_unit/test_schemas.py -v  # 单文件详细输出
"""

import sys
from pathlib import Path

import pytest

# 确保 app 包可被导入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


# ── 通用 fixtures ──────────────────────────────────────────


@pytest.fixture
def sample_clause_text():
    """一段典型的标书条款文本"""
    return "变压器应满足IP54防护等级要求，质保期不少于5年，且投标人须提供完整的出厂检测报告。"


@pytest.fixture
def sample_v1_rules():
    """
    V1 技术评审候选规则 (模拟检索结果)

    注意: V1 实际数据中 rectification_guidance 和 category 恒为空。
    核增/注意关键词写在 standard_opinion 中。
    """
    return [
        {
            "rule_id": "TECH-001",
            "vector_score": 0.88,
            "rrf_score": 0.032,
            "payload": {
                "rule_id": "TECH-001",
                "rule_content": "投标方未提供变压器出厂检测报告，导致验收时无法确认设备性能参数。",
                "standard_opinion": "投标方必须提供变压器的完整出厂检测报告，包括绝缘电阻、变比、空载损耗等关键参数。",
                "rectification_guidance": "",
                "keywords": "变压器,检测报告",
                "synonyms": "变电设备,试验报告",
                "category": "",
            },
        },
        {
            "rule_id": "TECH-002",
            "vector_score": 0.72,
            "rrf_score": 0.028,
            "payload": {
                "rule_id": "TECH-002",
                "rule_content": "标书未明确防护等级要求，现场安装后发现设备不满足户外使用条件。",
                "standard_opinion": "注意核增：确认是否需要增加户外防护箱体。标书应明确设备的防护等级（如IP54/IP65），确保满足安装环境要求。",
                "rectification_guidance": "",
                "keywords": "防护等级,IP54",
                "synonyms": "防护,外壳",
                "category": "",
            },
        },
    ]


@pytest.fixture
def sample_v2_rules():
    """V2 商务评审候选规则 (模拟检索结果)"""
    return [
        {
            "rule_id": "BIZ-001",
            "vector_score": 0.91,
            "rrf_score": 0.033,
            "payload": {
                "rule_id": "BIZ-001",
                "rule_content": "业主要求质保期为5年，远超行业标准的3年质保期，将大幅增加我司成本。",
                "standard_opinion": "质保期不应超过3年，超出部分应另行报价。",
                "expected_clause": "质保期为自并网之日起3年。",
                "keywords": "质保期,质保",
                "synonyms": "质量保证期,保修期",
                "category": "商务条款-质保",
            },
        },
        {
            "rule_id": "BIZ-002",
            "vector_score": 0.65,
            "rrf_score": 0.016,
            "payload": {
                "rule_id": "BIZ-002",
                "rule_content": "业主要求可利用率保证值≥99%，且未达标时按发电量损失全额赔偿。",
                "standard_opinion": "可利用率保证值应不超过97%，赔偿上限不超过合同总价的10%。",
                "expected_clause": "可利用率保证值为97%，违约金上限为合同总价的10%。",
                "keywords": "可利用率,PBA",
                "synonyms": "可用率,利用率",
                "category": "商务条款-性能保证",
            },
        },
    ]


@pytest.fixture
def review_context_tech():
    """V1 技术评审上下文"""
    from app.core.context import ReviewContextFactory
    factory = ReviewContextFactory()
    return factory.create("technical")


@pytest.fixture
def review_context_biz():
    """V2 商务评审上下文"""
    from app.core.context import ReviewContextFactory
    factory = ReviewContextFactory()
    return factory.create("business")
