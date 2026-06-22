"""
调用 GET /config/parameters 接口，获取所有运行时可调参数，
逐个输出参数及详细介绍到控制台，并保存到文件。
"""

import io
import json
import sys
import urllib.request
from datetime import datetime

# Windows 终端 GBK 兼容：强制 UTF-8 输出
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

API_URL = "http://localhost:8000/api/v1/config/parameters"
OUTPUT_FILE = "runtime_parameters.json"

# ── 参数详细介绍 ──────────────────────────────────────────────
PARAM_GUIDE = {
    # ── RetrievalConfig ──
    "RetrievalConfig.SIMILARITY_GATE_THRESHOLD": {
        "title": "相似度门控阈值",
        "desc": (
            "检索阶段，向量召回的 Top1 规则分数若低于此阈值，直接判定该条款"
            "「无风险」跳过，不再进入后续 LLM 判决。这是第一道漏斗，用来过滤"
            "明显无关的条款，节省 LLM 调用成本。\n"
            "    调高 -> 过滤更激进，漏检风险上升；调低 -> 更多条款进入后续流程，成本上升。"
        ),
    },
    "RetrievalConfig.MMR_LAMBDA": {
        "title": "MMR 多样性权衡参数",
        "desc": (
            "Maximal Marginal Relevance 算法用于在召回的候选规则中去除冗余、"
            "保持多样性。lambda 越接近 1 越偏向「选最相似的」；越接近 0 越偏向"
            "「选最不重复的」。\n"
            "    0.6 是一个偏相关性的平衡值，既保证匹配质量，又避免召回的规则全是同义重复。"
        ),
    },
    "RetrievalConfig.CROSS_ENCODER_THRESHOLD": {
        "title": "CrossEncoder 精排阈值",
        "desc": (
            "对经过 MMR 过滤后的候选规则，用 CrossEncoder 模型做精细打分。"
            "分数低于此阈值的规则被淘汰，不进入 LLM 判决。这是检索阶段的最后一道过滤。\n"
            "    调高 -> 只有高度匹配的规则才送 LLM，精度高但可能漏；"
            "调低 -> 更多规则进入 LLM，召回率高但成本高。"
        ),
    },
    "RetrievalConfig.RRF_K": {
        "title": "RRF 融合排序平滑常数",
        "desc": (
            "Reciprocal Rank Fusion 将向量检索和 BM25 关键词检索的两路排名融合为"
            "一路。公式: score = sum(1/(k + rank_i))。k 越大，排名差异的影响越平滑，"
            "排名靠后的文档也能获得一定分数。\n"
            "    60 是学术界常用的标准值，一般无需调整。"
        ),
    },
    "RetrievalConfig.HYBRID_SEARCH_TOP_K": {
        "title": "混合检索召回数量上限",
        "desc": (
            "向量检索和 BM25 各返回 Top-K 条规则，然后 RRF 融合。"
            "这是两路检索各自返回的条数。\n"
            "    调大 -> 召回更多候选，覆盖面广但后续处理量大；"
            "调小 -> 速度快但可能漏召回。"
        ),
    },
    "RetrievalConfig.FINAL_TOP_K": {
        "title": "最终送入 LLM 的规则数量上限",
        "desc": (
            "经过相似度门控 -> MMR -> CrossEncoder 三层过滤后，最多保留 N 条规则"
            "交给 LLM 做条款判决。\n"
            "    3 意味着每个条款最多由 3 条规则联合判断，平衡精度和 LLM token 消耗。"
        ),
    },
    "RetrievalConfig.MMR_TOP_K": {
        "title": "MMR 去重后保留的规则数量",
        "desc": (
            "从 HYBRID_SEARCH_TOP_K 召回的候选中，通过 MMR 多样性筛选后保留的条数，"
            "之后再送 CrossEncoder 精排。\n"
            "    6 -> CrossEncoder 最多处理 6 条候选，是一个精度与性能的折中值。"
        ),
    },
    # ── PipelineConfig ──
    "PipelineConfig.CHUNK_SIZE": {
        "title": "Pipeline 每批处理的条款数",
        "desc": (
            "主循环将文档所有条款按此大小分批，每批并行执行「检索 -> 判决」。\n"
            "    调小 -> 适合调试，日志更清晰；调大 -> 生产环境吞吐更高。"
        ),
    },
    "PipelineConfig.MAX_ENRICHED_LEN": {
        "title": "规则侧文本截断长度",
        "desc": (
            "CrossEncoder 打分时，将规则的 rule_content + standard_opinion + "
            "rectification_guidance 拼接后截断到此字符数，防止过长文本影响打分"
            "模型性能。"
        ),
    },
    # ── DocumentConfig ──
    "DocumentConfig.MAX_CHUNK_LENGTH": {
        "title": "单个条款 chunk 的最大字符数",
        "desc": (
            "文档解析时，若一个段落/单元格的文本超过此长度，会用滑动窗口切分为"
            "多个 chunk。\n"
            "    300 字大约是一小段话的长度，保证每个 chunk 语义相对完整。"
        ),
    },
    "DocumentConfig.OVERLAP_LENGTH": {
        "title": "滑动窗口重叠字符数",
        "desc": (
            "相邻 chunk 之间保留此字符数的重叠，防止在切分边界处把一个完整句子/"
            "语义截断。\n"
            "    40 字约等于 1-2 句话，保证上下文衔接。"
        ),
    },
    "DocumentConfig.MAX_TABLE_DEPTH": {
        "title": "表格嵌套解析最大深度",
        "desc": (
            "Word 文档中表格可能嵌套（表格里套表格），此参数限制递归解析的最大"
            "层级，防止无限递归或性能问题。"
        ),
    },
    # ── Settings ──
    "Settings.llm_model": {
        "title": "主 LLM 模型名称",
        "desc": (
            "用于条款判决（判断条款是否违规）的核心模型，要求推理能力强，"
            "使用通义千问 qwen-plus。"
        ),
    },
    "Settings.llm_model_flash": {
        "title": "轻量 LLM 模型名称",
        "desc": (
            "用于关键词/同义词提取等辅助任务，速度优先，使用通义千问 qwen-flash，"
            "成本更低、响应更快。"
        ),
    },
    "Settings.llm_concurrency_limit": {
        "title": "LLM 并发请求上限",
        "desc": (
            "线程池大小，控制同时向 LLM API 发出的最大请求数，防止触发 API 限流。"
        ),
    },
    "Settings.llm_request_timeout": {
        "title": "LLM 单次请求超时时间（秒）",
        "desc": (
            "超过此时间未收到响应则判定超时失败，该条款跳过并记录错误。"
        ),
    },
    "Settings.worker_polling_interval": {
        "title": "Worker 轮询间隔（秒）",
        "desc": (
            "后台 Worker 每隔此秒数查询一次数据库，看有没有新的待处理评审任务。"
        ),
    },
    "Settings.worker_max_concurrent": {
        "title": "Worker 最大并发任务数",
        "desc": (
            "同一时间最多并行处理的评审任务数量。1 表示串行处理，适合单机部署；"
            "多实例时可适当调大。"
        ),
    },
}

# ── 分组标题 ──────────────────────────────────────────────────
GROUP_TITLES = {
    "RetrievalConfig": "检索引擎参数",
    "PipelineConfig": "管线参数",
    "DocumentConfig": "文档解析参数",
    "Settings": "系统设置",
}


def fetch_parameters():
    """调用 API 获取参数"""
    req = urllib.request.Request(API_URL, method="GET")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def print_detail(params):
    """逐个输出参数及其详细介绍到控制台"""
    print()
    print("=" * 66)
    print("  智能化标书评审系统 V2.0 -- 运行时可调参数")
    print("=" * 66)
    print("  接口 : %s" % API_URL)
    print("  时间 : %s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    print("  总数 : %d 个参数" % len(params))
    overridden_count = sum(1 for p in params if p["is_overridden"])
    print("  覆盖 : %d/%d 个参数已被修改" % (overridden_count, len(params)))
    print("=" * 66)

    current_group = ""
    idx = 0

    for p in params:
        group = p["group"]

        # 分组标题
        if group != current_group:
            current_group = group
            title = GROUP_TITLES.get(group, group)
            print()
            print("-" * 66)
            print("  [分组] %s  (%s)" % (title, group))
            print("-" * 66)
            idx = 0

        idx += 1
        name = p["name"]
        guide = PARAM_GUIDE.get(name, {})
        short_name = name.split(".")[-1]
        overridden_tag = "  * 已覆盖" if p["is_overridden"] else ""

        print()
        print("  %2d. %s%s" % (idx, short_name, overridden_tag))
        print("      全名   : %s" % name)
        print("      标题   : %s" % guide.get("title", "-"))
        print("      类型   : %s" % p["type"])
        print("      当前值 : %s  (默认: %s)" % (p["current_value"], p["default_value"]))

        # 描述
        desc = guide.get("desc", "暂无说明")
        for line in desc.split("\n"):
            print("      %s" % line)

    print()
    print("=" * 66)
    print("  流程概览:")
    print("  文档解析 -> 检索引擎 -> LLM 判决")
    print("=" * 66)
    print()
    print("  文档解析                     检索引擎                           LLM 判决")
    print("  ---------                   --------                           --------")
    print("  段落/表格解析                向量+BM25 各取 HYBRID_SEARCH_TOP_K")
    print("    |                            |")
    print("  按 MAX_CHUNK_LENGTH          RRF 融合 (RRF_K)")
    print("    + OVERLAP_LENGTH             |")
    print("    切分 chunk                  相似度门控 (SIMILARITY_GATE_THRESHOLD)")
    print("    |                            |")
    print("  按 CHUNK_SIZE 分批           MMR 去重 -> 保留 MMR_TOP_K")
    print("  并行处理                       |")
    print("                              CrossEncoder 精排 (CROSS_ENCODER_THRESHOLD)")
    print("                                 |")
    print("                              截取 FINAL_TOP_K 条规则")
    print("                                 |")
    print("                              LLM 判决 (llm_model, 并发 llm_concurrency_limit)")
    print()


def save_to_file(data):
    """保存到 JSON 文件"""
    output = {
        "api_url": API_URL,
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(data["parameters"]),
        "parameters": data["parameters"],
    }
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print("[OK] 已保存到文件: %s" % OUTPUT_FILE)


def main():
    try:
        data = fetch_parameters()
        print_detail(data["parameters"])
        save_to_file(data)
    except urllib.error.URLError as e:
        print("[ERROR] 无法连接 API 服务: %s" % e)
        print("        请确认服务已启动: python main.py")
    except Exception as e:
        print("[ERROR] 发生错误: %s" % e)


if __name__ == "__main__":
    main()
