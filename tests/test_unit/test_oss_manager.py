"""
OSSManager 单元测试

覆盖: 正常下载/上传、目录自动创建、NoSuchKey 异常、本地文件不存在检查、签名 URL 生成、
      连接信息格式化、连通性检测、报错时包含连接信息
"""

import pytest
from unittest.mock import MagicMock, patch, call
from pathlib import Path

from app.core.exceptions import StorageError
from app.infrastructure.storage.oss_manager import OSSManager


# ── Fixtures ────────────────────────────────────────────────


@pytest.fixture
def mock_oss_settings():
    settings = MagicMock()
    settings.aliyun_ak_id = "test-ak-id"
    settings.aliyun_ak_secret = "test-ak-secret"
    settings.oss_endpoint = "https://oss-cn-hangzhou.aliyuncs.com"
    settings.oss_bucket_name = "test-bucket"
    return settings


@pytest.fixture
def mock_oss2():
    """Mock oss2 模块"""
    with patch("app.infrastructure.storage.oss_manager.oss2") as mock:
        mock_bucket = MagicMock()
        mock.Bucket.return_value = mock_bucket
        mock.Auth.return_value = MagicMock()

        # 模拟 NoSuchKey 异常
        mock.exceptions = MagicMock()
        mock.exceptions.NoSuchKey = type("NoSuchKey", (Exception,), {})

        yield mock, mock_bucket


@pytest.fixture
def oss_manager(mock_oss_settings, mock_oss2):
    """创建 OSSManager 实例"""
    with patch("app.infrastructure.storage.oss_manager.get_settings", return_value=mock_oss_settings):
        from app.infrastructure.storage.oss_manager import OSSManager
        return OSSManager()


# ── 下载测试 ────────────────────────────────────────────────


class TestOSSDownload:
    """OSSManager.download() 测试"""

    def test_normal_download(self, oss_manager, mock_oss2, tmp_path):
        """正常下载返回 local_path"""
        _, mock_bucket = mock_oss2
        local_path = str(tmp_path / "subdir" / "test.docx")

        result = oss_manager.download("uploads/test.docx", local_path)

        assert result == local_path
        mock_bucket.get_object_to_file.assert_called_once_with("uploads/test.docx", local_path)

    def test_download_creates_parent_dirs(self, oss_manager, mock_oss2, tmp_path):
        """下载时自动创建父目录"""
        _, mock_bucket = mock_oss2
        local_path = str(tmp_path / "deep" / "nested" / "dir" / "file.docx")

        oss_manager.download("key", local_path)

        assert Path(local_path).parent.exists()

    def test_download_no_such_key(self, oss_manager, mock_oss2, tmp_path):
        """下载不存在的 OSS Key 抛出 StorageError"""
        mock_oss, mock_bucket = mock_oss2
        mock_bucket.get_object_to_file.side_effect = mock_oss.exceptions.NoSuchKey("not found")

        with pytest.raises(StorageError, match="文件不存在"):
            oss_manager.download("nonexistent.docx", str(tmp_path / "file.docx"))

    def test_download_generic_error(self, oss_manager, mock_oss2, tmp_path):
        """下载时其他异常被包装为 StorageError"""
        _, mock_bucket = mock_oss2
        mock_bucket.get_object_to_file.side_effect = RuntimeError("network error")

        with pytest.raises(StorageError, match="下载失败"):
            oss_manager.download("key", str(tmp_path / "file.docx"))


# ── 上传测试 ────────────────────────────────────────────────


class TestOSSUpload:
    """OSSManager.upload() 测试"""

    def test_normal_upload(self, oss_manager, mock_oss2, tmp_path):
        """正常上传返回 oss_key"""
        _, mock_bucket = mock_oss2
        local_file = tmp_path / "test.docx"
        local_file.write_text("content")

        result = oss_manager.upload(str(local_file), "uploads/test.docx")

        assert result == "uploads/test.docx"
        mock_bucket.put_object_from_file.assert_called_once()

    def test_upload_local_file_not_exists(self, oss_manager):
        """上传不存在的本地文件抛出 StorageError"""
        with pytest.raises(StorageError, match="本地文件不存在"):
            oss_manager.upload("/nonexistent/file.docx", "uploads/test.docx")

    def test_upload_sdk_error(self, oss_manager, mock_oss2, tmp_path):
        """OSS SDK 上传失败被包装为 StorageError"""
        _, mock_bucket = mock_oss2
        local_file = tmp_path / "test.docx"
        local_file.write_text("content")
        mock_bucket.put_object_from_file.side_effect = RuntimeError("upload failed")

        with pytest.raises(StorageError, match="上传失败"):
            oss_manager.upload(str(local_file), "uploads/test.docx")


# ── 签名 URL 测试 ──────────────────────────────────────────


class TestOSSSignedURL:
    """OSSManager.generate_signed_url() 测试"""

    def test_generate_signed_url(self, oss_manager, mock_oss2):
        """正常生成签名 URL"""
        _, mock_bucket = mock_oss2
        mock_bucket.sign_url.return_value = "https://bucket.oss.com/file?sign=xxx"

        result = oss_manager.generate_signed_url("uploads/test.docx", expires=7200)

        assert "sign=xxx" in result
        mock_bucket.sign_url.assert_called_once_with("GET", "uploads/test.docx", 7200)

    def test_generate_signed_url_default_expires(self, oss_manager, mock_oss2):
        """默认有效期 3600 秒"""
        _, mock_bucket = mock_oss2
        mock_bucket.sign_url.return_value = "https://bucket.oss.com/file?sign=xxx"

        oss_manager.generate_signed_url("key")

        mock_bucket.sign_url.assert_called_once_with("GET", "key", 3600)

    def test_generate_signed_url_error(self, oss_manager, mock_oss2):
        """签名 URL 生成失败抛出 StorageError"""
        _, mock_bucket = mock_oss2
        mock_bucket.sign_url.side_effect = RuntimeError("sign failed")

        with pytest.raises(StorageError, match="签名 URL 生成失败"):
            oss_manager.generate_signed_url("key")


# ── 连接信息测试 ───────────────────────────────────────────


class TestConnInfo:
    """OSSManager._conn_info() 测试"""

    def test_conn_info_contains_endpoint(self, oss_manager):
        """连接信息包含 endpoint"""
        info = oss_manager._conn_info()
        assert "endpoint=" in info
        assert "oss-cn-hangzhou" in info

    def test_conn_info_contains_bucket(self, oss_manager):
        """连接信息包含 bucket"""
        info = oss_manager._conn_info()
        assert "bucket=test-bucket" in info

    def test_conn_info_contains_ak(self, oss_manager):
        """连接信息包含完整 AK ID"""
        info = oss_manager._conn_info()
        assert "ak_id=test-ak-id" in info


# ── 连通性检测测试 ─────────────────────────────────────────


class TestCheckConnectivity:
    """OSSManager.check_connectivity() 测试"""

    def test_connectivity_success(self, oss_manager, mock_oss2):
        """连通性检测成功返回 ok=True"""
        _, mock_bucket = mock_oss2
        mock_bucket.list_objects.return_value = MagicMock()

        result = oss_manager.check_connectivity()

        assert result["ok"] is True
        assert "成功" in result["message"]
        assert "conn_info" in result

    def test_connectivity_failure(self, oss_manager, mock_oss2):
        """连通性检测失败返回 ok=False 和错误信息"""
        _, mock_bucket = mock_oss2
        mock_bucket.list_objects.side_effect = RuntimeError("connection refused")

        result = oss_manager.check_connectivity()

        assert result["ok"] is False
        assert "失败" in result["message"]
        assert "RuntimeError" in result["message"]


# ── 报错包含连接信息测试 ───────────────────────────────────


class TestErrorContainsConnInfo:
    """验证 OSS 操作失败时 StorageError 包含连接信息"""

    def test_download_error_has_conn_info(self, oss_manager, mock_oss2, tmp_path):
        """下载失败的错误消息包含连接信息"""
        _, mock_bucket = mock_oss2
        mock_bucket.get_object_to_file.side_effect = RuntimeError("network error")

        with pytest.raises(StorageError) as exc_info:
            oss_manager.download("key", str(tmp_path / "file.docx"))

        assert "endpoint=" in str(exc_info.value.message)
        assert "bucket=" in str(exc_info.value.message)

    def test_upload_error_has_conn_info(self, oss_manager, mock_oss2, tmp_path):
        """上传失败的错误消息包含连接信息"""
        _, mock_bucket = mock_oss2
        local_file = tmp_path / "test.docx"
        local_file.write_text("content")
        mock_bucket.put_object_from_file.side_effect = RuntimeError("upload failed")

        with pytest.raises(StorageError) as exc_info:
            oss_manager.upload(str(local_file), "uploads/test.docx")

        assert "endpoint=" in str(exc_info.value.message)
        assert "bucket=" in str(exc_info.value.message)

    def test_sign_error_has_conn_info(self, oss_manager, mock_oss2):
        """签名URL失败的错误消息包含连接信息"""
        _, mock_bucket = mock_oss2
        mock_bucket.sign_url.side_effect = RuntimeError("sign failed")

        with pytest.raises(StorageError) as exc_info:
            oss_manager.generate_signed_url("key")

        assert "endpoint=" in str(exc_info.value.message)
        assert "bucket=" in str(exc_info.value.message)
