"""
BM25 倒排索引管理模块

基于 rank_bm25 + jieba 分词实现本地内存检索。
采用 filelock 跨进程文件锁保护全量同步操作，
解决多 Worker 并发执行 full_sync 时的竞态崩溃问题。
"""

from __future__ import annotations

import os
import pickle
import sys
from pathlib import Path
from typing import Any, Optional

import jieba
from filelock import FileLock, Timeout
from rank_bm25 import BM25Okapi

from app.core.config import BASE_DIR, get_settings
from app.core.constants import RetrievalConfig
from app.core.exceptions import IndexError_
from app.core.logger import logger


# BM25 索引缓存目录
_INDEX_CACHE_DIR = Path("/app/bm25_cache")

# Windows 使用强制锁，需要更长的超时时间
_LOCK_TIMEOUT = 600 if sys.platform == "win32" else 300


class BM25Manager:
    """BM25 倒排索引管理器"""

    def __init__(self):
        self._indexes: dict[str, BM25Okapi] = {}  # key → BM25 实例
        self._corpus_map: dict[str, list[dict]] = {}  # key → 原始规则列表
        self._stopwords: dict[str, set[str]] = {}  # key → 停用词集合
        _INDEX_CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def _load_stopwords(self, stopwords_path: str) -> set[str]:
        """加载停用词表"""
        if stopwords_path in self._stopwords:
            return self._stopwords[stopwords_path]

        stopwords = set()
        path = Path(stopwords_path)
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    word = line.strip()
                    if word:
                        stopwords.add(word)
            logger.info("已加载停用词表: %s (%d 词)", path.name, len(stopwords))
        else:
            logger.warning("停用词表不存在: %s，使用空词表", stopwords_path)

        self._stopwords[stopwords_path] = stopwords
        return stopwords

    def _tokenize(self, text: str, stopwords: set[str]) -> list[str]:
        """jieba 分词 + 停用词过滤"""
        tokens = jieba.lcut(text)
        return [t.strip() for t in tokens if t.strip() and t.strip() not in stopwords]

    def _get_cache_path(self, index_key: str) -> Path:
        """获取索引缓存文件路径"""
        return _INDEX_CACHE_DIR / f"{index_key}.pkl"

    def _get_lock_path(self, index_key: str) -> str:
        """获取锁文件路径"""
        return str(_INDEX_CACHE_DIR / f"{index_key}.lock")

    def full_sync(
        self,
        index_key: str,
        rules: list[dict[str, Any]],
        stopwords_path: str,
    ) -> int:
        """
        全量同步 BM25 索引 (带跨进程文件锁保护)

        Args:
            index_key: 索引标识 (如 "tech", "biz")
            rules: 规则列表 (来自 MySQL)
            stopwords_path: 停用词表路径

        Returns:
            成功索引的规则数量
        """
        lock_path = self._get_lock_path(index_key)
        lock = FileLock(lock_path, timeout=_LOCK_TIMEOUT)

        try:
            with lock:
                return self._do_full_sync(index_key, rules, stopwords_path)
        except Timeout:
            raise IndexError_(
                f"BM25 全量同步超时 (获取锁失败): {index_key}",
                detail=f"lock_path={lock_path}",
            )

    def _do_full_sync(
        self,
        index_key: str,
        rules: list[dict[str, Any]],
        stopwords_path: str,
    ) -> int:
        """实际执行全量同步 (已在锁保护下)"""
        stopwords = self._load_stopwords(stopwords_path)

        # 构建分词语料库
        tokenized_corpus = []
        valid_rules = []

        for rule in rules:
            # 拼接非空文本字段用于分词 (跳过空字段避免无意义分词)
            text_parts = []
            for field in ["rule_content", "standard_opinion",
                          "keywords", "synonyms",
                          "rectification_guidance"]:
                val = (rule.get(field, "") or "").strip()
                if val:
                    text_parts.append(val)

            combined_text = " ".join(text_parts)
            tokens = self._tokenize(combined_text, stopwords)

            if tokens:
                tokenized_corpus.append(tokens)
                valid_rules.append(rule)

        if not tokenized_corpus:
            logger.warning("BM25 同步: 没有有效的分词结果 (index_key=%s)", index_key)
            return 0

        # 构建 BM25 索引
        bm25 = BM25Okapi(tokenized_corpus)
        self._indexes[index_key] = bm25
        self._corpus_map[index_key] = valid_rules

        # 缓存到磁盘
        cache_path = self._get_cache_path(index_key)
        try:
            with open(cache_path, "wb") as f:
                pickle.dump({
                    "bm25": bm25,
                    "corpus": valid_rules,
                }, f)
        except Exception as e:
            logger.warning("BM25 索引缓存写入失败: %s", e)

        logger.info(
            "BM25 全量同步完成: index_key=%s, 规则数=%d",
            index_key,
            len(valid_rules),
        )
        return len(valid_rules)

    def search(
        self,
        query: str,
        index_key: str,
        stopwords_path: str,
        top_k: int = RetrievalConfig.HYBRID_SEARCH_TOP_K,
    ) -> list[dict[str, Any]]:
        """
        BM25 关键词检索

        Args:
            query: 查询文本
            index_key: 索引标识
            stopwords_path: 停用词表路径
            top_k: 返回结果数

        Returns:
            检索结果列表，每项包含:
                - rule_id: 规则 ID
                - bm25_score: BM25 得分
                - payload: 规则完整数据
        """
        # 懒加载索引
        if index_key not in self._indexes:
            self._try_load_cache(index_key)

        if index_key not in self._indexes:
            logger.warning("BM25 索引不存在: %s，返回空结果", index_key)
            return []

        bm25 = self._indexes[index_key]
        corpus = self._corpus_map[index_key]
        stopwords = self._load_stopwords(stopwords_path)

        # 分词查询
        tokenized_query = self._tokenize(query, stopwords)
        if not tokenized_query:
            return []

        # BM25 检索
        scores = bm25.get_scores(tokenized_query)

        # 按分数排序，取 Top-K
        scored_indices = sorted(
            range(len(scores)),
            key=lambda i: scores[i],
            reverse=True,
        )[:top_k]

        results = []
        for idx in scored_indices:
            if scores[idx] <= 0:
                break
            rule = corpus[idx]
            payload = {
                "rule_id": rule.get("rule_id", ""),
                "rule_content": rule.get("rule_content", ""),
                "standard_opinion": rule.get("standard_opinion", ""),
                "keywords": rule.get("keywords", ""),
            }
            # 仅写入非空的可选字段
            for opt_field in ("rectification_guidance",
                               "synonyms", "category"):
                val = (rule.get(opt_field, "") or "").strip()
                if val:
                    payload[opt_field] = val

            results.append({
                "rule_id": rule.get("rule_id", f"rule_{idx}"),
                "bm25_score": float(scores[idx]),
                "payload": payload,
            })

        return results

    def _try_load_cache(self, index_key: str) -> None:
        """尝试从磁盘缓存加载 BM25 索引"""
        cache_path = self._get_cache_path(index_key)
        if cache_path.exists():
            try:
                with open(cache_path, "rb") as f:
                    data = pickle.load(f)
                self._indexes[index_key] = data["bm25"]
                self._corpus_map[index_key] = data["corpus"]
                logger.info("BM25 索引已从缓存加载: %s", index_key)
            except Exception as e:
                logger.warning("BM25 缓存加载失败: %s, error=%s", index_key, e)
