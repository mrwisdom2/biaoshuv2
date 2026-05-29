"""
大模型客户端模块

封装通义千问 (qwen-plus) 的 DashScope SDK 调用。
内部集成 tenacity 重试机制和 ThreadPoolExecutor 并发管控。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, Future
from typing import Any, Optional

import dashscope
from dashscope import Generation
from tenacity import (
    retry,
    stop_after_attempt,
    wait_fixed,
    retry_if_exception_type,
    before_sleep_log,
)

from app.core.config import get_settings
from app.core.exceptions import LLMError, LLMTimeoutError
from app.core.logger import logger


class LLMClient:
    """
    大模型客户端 — 封装 DashScope API 调用

    特性:
    - tenacity 3 次重试 + 2s 固定间隔
    - ThreadPoolExecutor 20 线程并发
    - 60s 单次超时
    """

    def __init__(self):
        settings = get_settings()
        dashscope.api_key = settings.llm_api_key

        self._model = settings.llm_model
        self._timeout = settings.llm_request_timeout
        self._executor = ThreadPoolExecutor(
            max_workers=settings.llm_concurrency_limit,
            thread_name_prefix="llm-worker",
        )
        logger.info(
            "LLM 客户端已初始化 (model=%s, concurrency=%d, timeout=%ds)",
            self._model,
            settings.llm_concurrency_limit,
            self._timeout,
        )

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_fixed(2),
        retry=retry_if_exception_type((TimeoutError, ConnectionError)),
        reraise=True,
        before_sleep=before_sleep_log(logger, "WARNING"),
    )
    def _call_api(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
    ) -> str:
        """
        单次 LLM API 调用 (带重试)

        Args:
            system_prompt: 系统人设提示词
            user_prompt: 用户提示词
            model: 模型名称 (默认使用配置的模型)

        Returns:
            LLM 原始回复文本

        Raises:
            LLMError: API 调用失败
            LLMTimeoutError: 调用超时
        """
        try:
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]

            response = Generation.call(
                model=model or self._model,
                messages=messages,
                result_format="message",
                temperature=0.01,  # 追求确定性输出
                timeout=self._timeout,
            )

            if response.status_code != 200:
                raise LLMError(
                    f"LLM API 返回错误: status={response.status_code}",
                    detail=response.message if hasattr(response, "message") else str(response),
                )

            # 提取回复文本
            content = response.output.choices[0].message.content
            return content

        except LLMError:
            raise
        except TimeoutError as e:
            raise LLMTimeoutError(
                f"LLM 调用超时 ({self._timeout}s)",
                detail=str(e),
            ) from e
        except ConnectionError as e:
            raise LLMError(
                "LLM 连接失败",
                detail=str(e),
            ) from e
        except Exception as e:
            raise LLMError(
                f"LLM 调用异常: {type(e).__name__}",
                detail=str(e),
            ) from e

    def call(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
    ) -> str:
        """
        同步调用 LLM (在当前线程执行)

        Args:
            system_prompt: 系统人设提示词
            user_prompt: 用户提示词
            model: 可选的模型覆盖

        Returns:
            LLM 原始回复文本
        """
        return self._call_api(system_prompt, user_prompt, model)

    def call_async(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
    ) -> Future:
        """
        异步提交 LLM 调用到线程池

        Args:
            system_prompt: 系统人设提示词
            user_prompt: 用户提示词
            model: 可选的模型覆盖

        Returns:
            Future 对象
        """
        return self._executor.submit(
            self._call_api,
            system_prompt,
            user_prompt,
            model,
        )

    def shutdown(self) -> None:
        """关闭线程池"""
        self._executor.shutdown(wait=True)
        logger.info("LLM 客户端线程池已关闭")
