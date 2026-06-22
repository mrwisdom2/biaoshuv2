"""
Config 单元测试

覆盖: Settings 全默认值构造、.env 值直接加载（无替换）、get_settings() 委托 ParameterManager
"""

import pytest
from unittest.mock import patch, MagicMock


class TestSettingsDefaults:
    """Settings 默认值测试"""

    def test_all_defaults(self):
        """无环境变量时 Settings 使用默认值"""
        from app.core.config import Settings
        s = Settings(_env_file=None)  # 跳过 .env 文件

        assert s.run_mode == "local"
        assert s.db_host == "127.0.0.1"
        assert s.db_port == 3306
        assert s.llm_model == "qwen-plus"
        assert s.llm_concurrency_limit == 40
        assert s.qdrant_host == "qdrant.platform"
        assert s.qdrant_port == 6333
        assert s.qdrant_embedding_dim == 1024
        assert s.redis_host == "redis-7.platform"
        assert s.redis_port == 6379
        assert s.kafka_enable is True
        assert s.worker_max_concurrent == 1

    def test_direct_values_no_replacement(self):
        """.env 中的值直接使用，无任何替换"""
        from app.core.config import Settings
        s = Settings(_env_file=None, redis_host="my-redis.local", qdrant_host="my-qdrant.local")

        assert s.redis_host == "my-redis.local"
        assert s.qdrant_host == "my-qdrant.local"

    def test_no_validator_transforms(self):
        """确认不存在 _fix_connection_values validator"""
        from app.core.config import Settings
        # 传入 Docker 服务名，不应被替换
        s = Settings(_env_file=None, redis_host="redis", qdrant_host="qdrant")

        assert s.redis_host == "redis"
        assert s.qdrant_host == "qdrant"


class TestGetSettings:
    """get_settings() 委托测试"""

    def test_delegates_to_parameter_manager(self):
        """get_settings() 委托 ParameterManager.get_settings()"""
        mock_settings = MagicMock()
        mock_pm = MagicMock()
        mock_pm.get_settings.return_value = mock_settings

        with patch("app.core.parameter_manager.get_parameter_manager", return_value=mock_pm):
            from app.core.config import get_settings
            result = get_settings()

        assert result is mock_settings
        mock_pm.get_settings.assert_called_once()
