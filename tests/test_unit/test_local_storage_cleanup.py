"""
单元测试: 本地存储清理 (Task 5.7)

验证 OSS 上传成功后 os.remove() 被正确调用:
- /upload 端点: OSS 成功 → 清理本地文件
- /upload 端点: OSS 失败 → 保留本地文件
- 清理函数: try/except 包裹，失败只记 warning 不抛异常

运行方式:
    pytest tests/test_unit/test_local_storage_cleanup.py -v
"""

import os
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from main import app


@pytest.fixture
def client():
    return TestClient(app)


class TestUploadEndpointCleanup:
    """POST /upload — OSS 上传后本地文件清理"""

    @patch("app.api.router.DocumentDAO")
    @patch("app.api.router.os.remove")
    def test_oss_upload_success_removes_local_file(self, mock_remove, mock_dao, client):
        """OSS 上传成功 → 本地临时文件被删除"""
        mock_dao.create_document.return_value = None

        with patch("app.infrastructure.storage.oss_manager.OSSManager") as mock_oss_cls:
            mock_oss = MagicMock()
            mock_oss_cls.return_value = mock_oss
            mock_oss.upload.return_value = None

            response = client.post(
                "/api/v1/upload",
                files={"file": ("test.docx", b"fake docx content", "application/octet-stream")},
            )

        assert response.status_code == 200
        mock_remove.assert_called_once()
        removed_path = mock_remove.call_args[0][0]
        assert "uploads" in removed_path
        assert removed_path.endswith(".docx")

    @patch("app.api.router.DocumentDAO")
    @patch("app.api.router.os.remove")
    def test_oss_upload_failure_keeps_local_file(self, mock_remove, mock_dao, client):
        """OSS 上传失败 → 本地文件保留（降级为本地路径）"""
        mock_dao.create_document.return_value = None

        with patch("app.infrastructure.storage.oss_manager.OSSManager") as mock_oss_cls:
            mock_oss = MagicMock()
            mock_oss_cls.return_value = mock_oss
            mock_oss.upload.side_effect = Exception("OSS connection failed")

            response = client.post(
                "/api/v1/upload",
                files={"file": ("test.docx", b"fake docx content", "application/octet-stream")},
            )

        assert response.status_code == 200
        mock_remove.assert_not_called()

    @patch("app.api.router.DocumentDAO")
    def test_oss_upload_failure_fallback_uses_local_path(self, mock_dao, client):
        """OSS 上传失败 → oss_key 降级为本地路径"""
        mock_dao.create_document.return_value = None

        with patch("app.infrastructure.storage.oss_manager.OSSManager") as mock_oss_cls:
            mock_oss = MagicMock()
            mock_oss_cls.return_value = mock_oss
            mock_oss.upload.side_effect = Exception("OSS unavailable")

            response = client.post(
                "/api/v1/upload",
                files={"file": ("fallback.docx", b"content", "application/octet-stream")},
            )

        assert response.status_code == 200
        call_kwargs = mock_dao.create_document.call_args[1]
        assert "local_storage" in call_kwargs["oss_key"] or "uploads" in call_kwargs["oss_key"]

    @patch("app.api.router.DocumentDAO")
    @patch("app.api.router.os.remove")
    def test_remove_failure_does_not_affect_upload_response(self, mock_remove, mock_dao, client):
        """os.remove 失败 → 不影响上传响应（仅 warning）"""
        mock_dao.create_document.return_value = None
        mock_remove.side_effect = OSError("Permission denied")

        with patch("app.infrastructure.storage.oss_manager.OSSManager") as mock_oss_cls:
            mock_oss = MagicMock()
            mock_oss_cls.return_value = mock_oss
            mock_oss.upload.return_value = None

            response = client.post(
                "/api/v1/upload",
                files={"file": ("test.docx", b"fake content", "application/octet-stream")},
            )

        # 即使 os.remove 失败，上传仍然成功
        assert response.status_code == 200
        assert response.json()["message"] == "文件上传成功"


class TestSafeCleanupPattern:
    """安全的文件清理模式验证 — try/except 包裹 os.remove"""

    def test_safe_remove_success(self, tmp_path):
        """正常删除文件"""
        test_file = tmp_path / "test.txt"
        test_file.write_text("hello")

        # 模拟 worker 中的清理模式
        try:
            os.remove(str(test_file))
        except OSError:
            pass

        assert not test_file.exists()

    def test_safe_remove_missing_file_no_raise(self, tmp_path):
        """文件不存在时 os.remove 抛 OSError，被 try/except 捕获"""
        fake_path = str(tmp_path / "nonexistent.txt")

        # 不应抛异常
        try:
            os.remove(fake_path)
        except OSError:
            pass  # 这就是 worker 中的模式

    def test_safe_remove_multiple_files(self, tmp_path):
        """批量清理多个文件，部分不存在不影响其他"""
        files = [
            tmp_path / "input.docx",
            tmp_path / "output.docx",
            tmp_path / "result.json",
        ]
        # 只创建前两个
        files[0].write_text("a")
        files[1].write_text("b")

        # 模拟 worker 的批量清理
        for fpath in files:
            try:
                os.remove(str(fpath))
            except OSError:
                pass

        assert not files[0].exists()
        assert not files[1].exists()
        # 第三个从未存在，也不报错
