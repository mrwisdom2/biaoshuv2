"""
单元测试: MySQL 连接池重试机制 (app/infrastructure/db/pool.py)

mock ConnectionPool 构造失败，验证 get_pool() 的指数退避重试行为:
- 首次成功: 无重试
- 临时失败后恢复: 正确重试次数和退避间隔
- 持续失败: 达到最大重试后抛出 RuntimeError

运行方式:
    pytest tests/test_unit/test_pool_retry.py -v
"""

import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))


@pytest.fixture(autouse=True)
def _reset_pool():
    """每个测试前后重置全局连接池单例"""
    import app.infrastructure.db.pool as pool_module
    pool_module._pool_instance = None
    yield
    pool_module._pool_instance = None


class TestGetPoolRetry:
    """get_pool() 指数退避重试测试"""

    @patch("app.infrastructure.db.pool.time.sleep")
    @patch("app.infrastructure.db.pool.ConnectionPool")
    def test_success_on_first_attempt_no_retry(self, mock_pool_cls, mock_sleep):
        """MySQL 首次可用，无重试延迟"""
        from app.infrastructure.db.pool import get_pool

        mock_pool_cls.return_value = MagicMock()

        result = get_pool()

        assert result is not None
        mock_pool_cls.assert_called_once()
        mock_sleep.assert_not_called()

    @patch("app.infrastructure.db.pool.time.sleep")
    @patch("app.infrastructure.db.pool.ConnectionPool")
    def test_success_after_3_failures(self, mock_pool_cls, mock_sleep):
        """MySQL 前 3 次不可用，第 4 次成功 — 验证退避间隔 2s, 4s, 8s"""
        from app.infrastructure.db.pool import get_pool

        # 前 3 次调用抛异常，第 4 次成功
        mock_pool_cls.side_effect = [
            ConnectionError("MySQL refused"),
            ConnectionError("MySQL refused"),
            ConnectionError("MySQL refused"),
            MagicMock(),  # 第 4 次成功
        ]

        result = get_pool()

        assert result is not None
        assert mock_pool_cls.call_count == 4
        # 验证退避间隔: 2s, 4s, 8s (3 次 sleep)
        assert mock_sleep.call_count == 3
        mock_sleep.assert_any_call(2)
        mock_sleep.assert_any_call(4)
        mock_sleep.assert_any_call(8)

    @patch("app.infrastructure.db.pool.time.sleep")
    @patch("app.infrastructure.db.pool.ConnectionPool")
    def test_failure_after_max_attempts(self, mock_pool_cls, mock_sleep):
        """MySQL 持续不可用，10 次重试后抛出 RuntimeError"""
        from app.infrastructure.db.pool import get_pool

        mock_pool_cls.side_effect = ConnectionError("MySQL down")

        with pytest.raises(RuntimeError, match="MySQL连接失败，已重试10次"):
            get_pool()

        assert mock_pool_cls.call_count == 10
        # 前 9 次有 sleep，第 10 次直接抛异常
        assert mock_sleep.call_count == 9

    @patch("app.infrastructure.db.pool.time.sleep")
    @patch("app.infrastructure.db.pool.ConnectionPool")
    def test_backoff_caps_at_30_seconds(self, mock_pool_cls, mock_sleep):
        """退避间隔上限为 30 秒 (delay = min(delay * 2, 30))"""
        from app.infrastructure.db.pool import get_pool

        # 模拟 8 次失败后成功
        mock_pool_cls.side_effect = [
            ConnectionError("fail"),
        ] * 8 + [MagicMock()]

        get_pool()

        # 退避序列: 2, 4, 8, 16, 30, 30, 30, 30 (共 8 次 sleep)
        sleep_calls = [call.args[0] for call in mock_sleep.call_args_list]
        assert sleep_calls == [2, 4, 8, 16, 30, 30, 30, 30]

    @patch("app.infrastructure.db.pool.time.sleep")
    @patch("app.infrastructure.db.pool.ConnectionPool")
    def test_cached_instance_no_retry(self, mock_pool_cls, mock_sleep):
        """第二次调用直接返回缓存实例，不重建"""
        from app.infrastructure.db.pool import get_pool

        mock_pool_cls.return_value = MagicMock()

        first = get_pool()
        second = get_pool()

        assert first is second
        mock_pool_cls.assert_called_once()
        mock_sleep.assert_not_called()
