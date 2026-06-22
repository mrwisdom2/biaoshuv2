"""
单元测试: Worker 存活探针脚本 (scripts/worker_healthcheck.py)

通过 mock 心跳文件内容验证探针判定逻辑:
- 新鲜心跳 → exit code 0 (HEALTHY)
- 过期心跳 → exit code 1 (UNHEALTHY)
- 文件不存在 → exit code 1
- 文件内容无效 → exit code 1

运行方式:
    pytest tests/test_unit/test_worker_healthcheck.py -v
"""

import sys
import time
from pathlib import Path
from unittest.mock import patch, mock_open

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from scripts.worker_healthcheck import main, TIMEOUT_SECONDS


class TestWorkerHealthcheck:
    """worker_healthcheck.py 探针判定测试"""

    @patch("scripts.worker_healthcheck.open", mock_open(read_data=""))
    def test_fresh_heartbeat_returns_0(self):
        """新鲜心跳（10 秒前）→ HEALTHY (exit 0)"""
        recent_ts = str(int(time.time()) - 10)
        with patch("scripts.worker_healthcheck.open", mock_open(read_data=recent_ts)):
            result = main()

        assert result == 0

    @patch("scripts.worker_healthcheck.open", mock_open(read_data=""))
    def test_stale_heartbeat_returns_1(self):
        """过期心跳（超时 300s + 1）→ UNHEALTHY (exit 1)"""
        stale_ts = str(int(time.time()) - TIMEOUT_SECONDS - 1)
        with patch("scripts.worker_healthcheck.open", mock_open(read_data=stale_ts)):
            result = main()

        assert result == 1

    def test_missing_file_returns_1(self):
        """心跳文件不存在 → UNHEALTHY (exit 1)"""
        with patch("scripts.worker_healthcheck.open", side_effect=FileNotFoundError):
            result = main()

        assert result == 1

    def test_invalid_content_returns_1(self):
        """心跳文件内容无效（非数字）→ UNHEALTHY (exit 1)"""
        with patch("scripts.worker_healthcheck.open", mock_open(read_data="not_a_number")):
            result = main()

        assert result == 1

    def test_empty_file_returns_1(self):
        """心跳文件为空 → UNHEALTHY (exit 1)"""
        with patch("scripts.worker_healthcheck.open", mock_open(read_data="")):
            result = main()

        assert result == 1

    @patch("scripts.worker_healthcheck.open", mock_open(read_data=""))
    def test_exactly_at_timeout_returns_1(self):
        """心跳恰好超时（age == TIMEOUT_SECONDS + 1）→ UNHEALTHY"""
        boundary_ts = str(int(time.time()) - TIMEOUT_SECONDS - 1)
        with patch("scripts.worker_healthcheck.open", mock_open(read_data=boundary_ts)):
            result = main()

        assert result == 1

    @patch("scripts.worker_healthcheck.open", mock_open(read_data=""))
    def test_just_within_timeout_returns_0(self):
        """心跳恰好在超时边界内（age == TIMEOUT_SECONDS - 1）→ HEALTHY"""
        within_ts = str(int(time.time()) - TIMEOUT_SECONDS + 1)
        with patch("scripts.worker_healthcheck.open", mock_open(read_data=within_ts)):
            result = main()

        assert result == 0

    def test_os_error_returns_1(self):
        """文件读取 OSError → UNHEALTHY (exit 1)"""
        with patch("scripts.worker_healthcheck.open", side_effect=OSError("Permission denied")):
            result = main()

        assert result == 1
