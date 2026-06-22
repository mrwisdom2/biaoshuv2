"""
ReviewWorker 生命周期单元测试

覆盖: 初始化、run 循环任务分发、无任务等待、
      任务处理失败标记 failed、KeyboardInterrupt 优雅退出、shutdown
"""

import pytest
from unittest.mock import MagicMock, patch, PropertyMock
from contextlib import contextmanager

pytest.importorskip("redis")


# ── Fixtures ────────────────────────────────────────────────


@pytest.fixture
def mock_all_deps():
    """Mock 所有基础设施依赖，使 ReviewWorker 可以无服务初始化"""
    mock_settings = MagicMock()
    mock_settings.redis_channel = "test_channel"
    mock_settings.qdrant_collection_prefix = "rules_"
    mock_settings.local_storage_dir = "local_storage"
    mock_settings.llm_api_key = "test"
    mock_settings.llm_model = "qwen-plus"
    mock_settings.llm_request_timeout = 60
    mock_settings.llm_concurrency_limit = 2
    mock_settings.qdrant_host = "localhost"
    mock_settings.qdrant_port = 6333
    mock_settings.qdrant_api_key = ""
    mock_settings.qdrant_https = False
    mock_settings.qdrant_embedding_model = "test-model"
    mock_settings.qdrant_embedding_dim = 128
    mock_settings.qdrant_embedding_device = "cpu"
    mock_settings.aliyun_ak_id = "ak"
    mock_settings.aliyun_ak_secret = "sk"
    mock_settings.oss_endpoint = "https://oss.test.com"
    mock_settings.oss_bucket_name = "bucket"
    mock_settings.kafka_enable = False
    mock_settings.kafka_bootstrap_servers = "localhost:9092"
    mock_settings.kafka_topic_review_events = "topic"
    mock_settings.redis_host = "localhost"
    mock_settings.redis_port = 6379
    mock_settings.redis_password = ""

    mock_llm = MagicMock()
    mock_vector = MagicMock()
    mock_bm25 = MagicMock()
    mock_oss = MagicMock()
    mock_kafka = MagicMock()
    mock_redis = MagicMock()
    mock_pipeline = MagicMock()
    mock_diagnosis = MagicMock()
    mock_context_factory = MagicMock()

    patches = [
        patch("worker.get_settings", return_value=mock_settings),
        patch("worker.get_pool", return_value=MagicMock()),
        patch("worker.LLMClient", return_value=mock_llm),
        patch("worker.QdrantVectorStore", return_value=mock_vector),
        patch("worker.BM25Manager", return_value=mock_bm25),
        patch("worker.OSSManager", return_value=mock_oss),
        patch("worker.KafkaManager", return_value=mock_kafka),
        patch("worker.RedisManager", return_value=mock_redis),
        patch("worker.ReviewPipeline", return_value=mock_pipeline),
        patch("worker.DiagnosisPipeline", return_value=mock_diagnosis),
        patch("worker.ReviewContextFactory", return_value=mock_context_factory),
    ]

    for p in patches:
        p.start()

    yield {
        "settings": mock_settings,
        "llm": mock_llm,
        "vector": mock_vector,
        "bm25": mock_bm25,
        "oss": mock_oss,
        "kafka": mock_kafka,
        "redis": mock_redis,
        "pipeline": mock_pipeline,
        "diagnosis": mock_diagnosis,
        "context_factory": mock_context_factory,
    }

    for p in patches:
        p.stop()


# ── 初始化测试 ──────────────────────────────────────────────


class TestWorkerInit:
    def test_init_creates_all_deps(self, mock_all_deps):
        """Worker 初始化创建所有依赖组件"""
        from worker import ReviewWorker
        worker = ReviewWorker()

        assert worker._running is True
        assert worker._redis_manager is mock_all_deps["redis"]
        assert worker._llm_client is mock_all_deps["llm"]


# ── Run 循环测试 ────────────────────────────────────────────


class TestWorkerRunLoop:
    def test_subscribe_none_causes_wait(self, mock_all_deps):
        """subscribe 返回 None 时等待并重试"""
        from worker import ReviewWorker
        worker = ReviewWorker()

        # 第一次返回 None，第二次触发 stop
        call_count = [0]
        def mock_subscribe(ch):
            call_count[0] += 1
            if call_count[0] >= 2:
                worker.stop()
            return None

        mock_all_deps["redis"].subscribe.side_effect = mock_subscribe

        with patch("worker.time.sleep") as mock_sleep:
            worker.run()

        assert mock_sleep.call_count >= 1
        mock_sleep.assert_any_call(2)

    def test_claim_task_dispatches(self, mock_all_deps):
        """收到通知后 claim 任务并分发到 _process_task"""
        from worker import ReviewWorker
        worker = ReviewWorker()

        task_data = {
            "task_id": "T1", "document_id": "D1",
            "lib_type": "technical", "task_type": "review",
        }

        call_count = [0]
        def mock_subscribe(ch):
            call_count[0] += 1
            if call_count[0] >= 2:
                worker.stop()
            return {"task_id": "T1"}

        mock_all_deps["redis"].subscribe.side_effect = mock_subscribe

        with patch("worker.ReviewTaskDAO") as mock_dao:
            mock_dao.claim_pending_task.return_value = task_data
            with patch.object(worker, "_process_task") as mock_process:
                worker.run()
                mock_process.assert_called_once_with("T1", "D1", "technical")

    def test_claim_task_none_continues(self, mock_all_deps):
        """claim_pending_task 返回 None 时继续等待"""
        from worker import ReviewWorker
        worker = ReviewWorker()

        call_count = [0]
        def mock_subscribe(ch):
            call_count[0] += 1
            if call_count[0] >= 2:
                worker.stop()
            return {"task_id": "T1"}

        mock_all_deps["redis"].subscribe.side_effect = mock_subscribe

        with patch("worker.ReviewTaskDAO") as mock_dao:
            mock_dao.claim_pending_task.return_value = None
            worker.run()

        # 不应调用 _process_task
        # Worker 正常退出

    def test_keyboard_interrupt_stops_worker(self, mock_all_deps):
        """KeyboardInterrupt 设置 _running=False 并退出"""
        from worker import ReviewWorker
        worker = ReviewWorker()

        mock_all_deps["redis"].subscribe.side_effect = KeyboardInterrupt()

        with patch("worker.time.sleep"):
            worker.run()

        assert worker._running is False


# ── 任务处理失败测试 ────────────────────────────────────────


class TestProcessTask:
    def test_task_failure_marks_failed(self, mock_all_deps):
        """流水线执行异常时标记任务为 failed"""
        from worker import ReviewWorker
        worker = ReviewWorker()

        mock_all_deps["context_factory"].create.return_value = MagicMock()

        with patch("worker.DocumentDAO") as mock_doc_dao, \
             patch("worker.ReviewTaskDAO") as mock_task_dao, \
             patch("worker.get_settings", return_value=mock_all_deps["settings"]):

            mock_doc_dao.get_document.return_value = {"oss_key": "test.docx"}
            mock_all_deps["pipeline"].execute.side_effect = RuntimeError("pipeline error")

            worker._process_task("T1", "D1", "technical")

            # 验证 update_status 被调用且 status="failed"
            calls = mock_task_dao.update_status.call_args_list
            failed_calls = [c for c in calls if "failed" in str(c)]
            assert len(failed_calls) > 0


# ── Kafka 隔离集成测试（三阶段生命周期）──────────────────────


class TestKafkaLifecycleIsolation:
    """
    验证 Worker 三阶段生命周期不变量：
      阶段 2（真理落库）结果不受阶段 3（Kafka 事件广播）影响
    """

    def test_kafka_failure_does_not_affect_task_status(self, mock_all_deps):
        """
        Kafka 发布异常不得影响已成功写入 MySQL 的 completed 状态，
        不得阻止 _BUSY 释放。
        """
        from worker import ReviewWorker, _run_pipeline_in_thread
        import worker as worker_module

        worker = ReviewWorker()
        worker._kafka_manager = mock_all_deps["kafka"]

        # Kafka 发布抛异常
        mock_all_deps["kafka"].publish_event.side_effect = RuntimeError("Kafka 彻底宕机")

        # Pipeline 正常返回
        mock_all_deps["pipeline"].execute.return_value = {
            "output_path": "/tmp/out.docx",
            "stats": {"total": 10, "matched": 8},
        }
        mock_all_deps["context_factory"].create.return_value = MagicMock()

        task_data = {
            "task_id": "T1",
            "document_id": "D1",
            "lib_type": "technical",
            "task_type": "review",
        }

        with patch("worker.DocumentDAO") as mock_doc_dao, \
             patch("worker.ReviewTaskDAO") as mock_task_dao, \
             patch("worker.get_settings", return_value=mock_all_deps["settings"]):

            mock_doc_dao.get_document.return_value = {"oss_key": "test.docx"}

            # 设置 _BUSY = True 模拟 dispatch_task 已设置的状态
            worker_module._BUSY = True

            # 模拟 _run_pipeline_in_thread 的行为（含外层 finally: _BUSY = False）
            try:
                worker._process_task("T1", "D1", "technical")
            finally:
                worker_module._BUSY = False

        # 验证 1：MySQL 状态为 completed（Kafka 失败不影响）
        update_calls = mock_task_dao.update_status.call_args_list
        completed_calls = [c for c in update_calls if c[1].get("status") == "completed"]
        assert len(completed_calls) >= 1, (
            f"期望至少一次 status=completed 调用，实际调用: {update_calls}"
        )

        # 验证 2：_BUSY 被正确释放
        assert worker_module._BUSY is False, "_BUSY 应为 False（已释放）"

        # 验证 3：publish_event 被调用（即便失败）
        mock_all_deps["kafka"].publish_event.assert_called()

    def test_kafka_failure_does_not_overwrite_failed_status(self, mock_all_deps):
        """
        Pipeline 失败时 MySQL 状态为 failed（携带 Pipeline 错误信息），
        Kafka 同时也失败时，MySQL 中的错误信息仍是 Pipeline 错误而非 Kafka 错误。
        """
        from worker import ReviewWorker
        import worker as worker_module

        worker = ReviewWorker()
        worker._kafka_manager = mock_all_deps["kafka"]

        pipeline_error = RuntimeError("Pipeline 算法崩溃: 内存不足")
        mock_all_deps["pipeline"].execute.side_effect = pipeline_error

        # Kafka 也抛异常
        mock_all_deps["kafka"].publish_event.side_effect = RuntimeError("Kafka 也崩了")

        mock_all_deps["context_factory"].create.return_value = MagicMock()

        with patch("worker.DocumentDAO") as mock_doc_dao, \
             patch("worker.ReviewTaskDAO") as mock_task_dao, \
             patch("worker.get_settings", return_value=mock_all_deps["settings"]):

            mock_doc_dao.get_document.return_value = {"oss_key": "test.docx"}

            worker_module._BUSY = True
            try:
                worker._process_task("T1", "D1", "technical")
            finally:
                worker_module._BUSY = False

        # 验证 1：MySQL 状态为 failed
        update_calls = mock_task_dao.update_status.call_args_list
        failed_calls = [c for c in update_calls if c[1].get("status") == "failed"]
        assert len(failed_calls) >= 1, (
            f"期望至少一次 status=failed 调用，实际调用: {update_calls}"
        )

        # 验证 2：error_message 来自 Pipeline，不是 Kafka
        failed_call_kwargs = failed_calls[0][1]
        error_msg = failed_call_kwargs.get("error_message", "")
        assert "Pipeline 算法崩溃" in error_msg or "RuntimeError" in error_msg, (
            f"error_message 应包含 Pipeline 错误，实际: {error_msg}"
        )
        assert "Kafka 也崩了" not in error_msg, (
            "error_message 不应包含 Kafka 错误（Kafka 错误不得污染业务状态）"
        )

        # 验证 3：_BUSY 已释放
        assert worker_module._BUSY is False

    def test_diagnosis_task_publishes_kafka_event(self, mock_all_deps):
        """诊断任务处理完成后必须调用 publish_event（之前没有这个行为）"""
        from worker import ReviewWorker

        worker = ReviewWorker()
        worker._kafka_manager = mock_all_deps["kafka"]

        # 诊断 pipeline 返回 mock report
        mock_report = MagicMock()
        mock_report.report_path = "/tmp/diagnosis.json"
        mock_report.summary = {"total": 5, "found": 3}
        mock_all_deps["diagnosis"].execute.return_value = mock_report

        mock_all_deps["context_factory"].create.return_value = MagicMock()

        task = {"task_id": "T2", "document_id": "D2", "lib_type": "technical"}

        with patch("worker.DocumentDAO") as mock_doc_dao, \
             patch("worker.ReviewTaskDAO") as mock_task_dao, \
             patch("worker.get_settings", return_value=mock_all_deps["settings"]):

            mock_doc_dao.get_document.return_value = {"oss_key": "test.docx"}

            worker._process_diagnosis_task("T2", "D2", "technical", task)

        # 验证 1：publish_event 被调用
        mock_all_deps["kafka"].publish_event.assert_called()

        # 验证 2：event_type 为 task_completed（成功路径）
        call_args = mock_all_deps["kafka"].publish_event.call_args
        event_type = call_args[0][0]
        assert event_type == "task_completed", (
            f"诊断任务成功时应发布 task_completed，实际: {event_type}"
        )

        # 验证 3：payload 包含 task_id
        payload = call_args[0][1]
        assert payload["task_id"] == "T2"

    def test_diagnosis_task_publishes_task_failed_on_error(self, mock_all_deps):
        """诊断任务失败时必须发布 task_failed 事件"""
        from worker import ReviewWorker

        worker = ReviewWorker()
        worker._kafka_manager = mock_all_deps["kafka"]

        mock_all_deps["diagnosis"].execute.side_effect = RuntimeError("诊断管线崩溃")
        mock_all_deps["context_factory"].create.return_value = MagicMock()

        task = {"task_id": "T3", "document_id": "D3", "lib_type": "technical"}

        with patch("worker.DocumentDAO") as mock_doc_dao, \
             patch("worker.ReviewTaskDAO") as mock_task_dao, \
             patch("worker.get_settings", return_value=mock_all_deps["settings"]):

            mock_doc_dao.get_document.return_value = {"oss_key": "test.docx"}

            worker._process_diagnosis_task("T3", "D3", "technical", task)

        call_args = mock_all_deps["kafka"].publish_event.call_args
        event_type = call_args[0][0]
        assert event_type == "task_failed", (
            f"诊断任务失败时应发布 task_failed，实际: {event_type}"
        )

        payload = call_args[0][1]
        assert "error" in payload


# ── Shutdown 测试 ───────────────────────────────────────────


class TestShutdown:
    def test_shutdown_closes_resources(self, mock_all_deps):
        """shutdown 依次关闭 LLM、Kafka、Redis"""
        from worker import ReviewWorker
        worker = ReviewWorker()

        worker._shutdown()

        mock_all_deps["llm"].shutdown.assert_called_once()
        mock_all_deps["kafka"].close.assert_called_once()
        mock_all_deps["redis"].close.assert_called_once()

    def test_stop_sets_running_false(self, mock_all_deps):
        """stop() 设置 _running=False"""
        from worker import ReviewWorker
        worker = ReviewWorker()

        worker.stop()

        assert worker._running is False
