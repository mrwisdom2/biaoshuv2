"""
阿里云 OSS 文件存储管理模块

封装 oss2 SDK，负责标书源文件下载与批注结果文档上传。
"""

from __future__ import annotations

from pathlib import Path

import oss2

from app.core.config import get_settings
from app.core.exceptions import StorageError
from app.core.logger import logger


class OSSManager:
    """阿里云 OSS 文件操作管理器"""

    def __init__(self):
        settings = get_settings()
        self._endpoint = settings.oss_endpoint
        self._bucket_name = settings.oss_bucket_name
        self._ak_id = settings.aliyun_ak_id

        auth = oss2.Auth(settings.aliyun_ak_id, settings.aliyun_ak_secret)
        self._bucket = oss2.Bucket(
            auth,
            settings.oss_endpoint,
            settings.oss_bucket_name,
        )
        logger.info(
            "OSS 管理器已初始化 (endpoint=%s, bucket=%s, ak_id=%s)",
            settings.oss_endpoint,
            settings.oss_bucket_name,
            settings.aliyun_ak_id,
        )

    def _conn_info(self) -> str:
        """返回格式化的 OSS 连接信息，用于错误诊断"""
        return (
            f"[OSS 连接信息] endpoint={self._endpoint}, "
            f"bucket={self._bucket_name}, "
            f"ak_id={self._ak_id}"
        )

    def check_connectivity(self) -> dict:
        """
        检测 OSS 连通性

        Returns:
            dict: {"ok": bool, "message": str, "conn_info": str}
        """
        conn_info = self._conn_info()
        try:
            # 尝试列出 bucket 下最多 1 个对象来验证连通性
            result = self._bucket.list_objects(prefix="", max_keys=1)
            logger.info("OSS 连通性检测成功: %s", conn_info)
            return {
                "ok": True,
                "message": "连接成功",
                "conn_info": conn_info,
            }
        except Exception as e:
            logger.error("OSS 连通性检测失败: %s, 错误: %s", conn_info, e)
            return {
                "ok": False,
                "message": f"连接失败: {type(e).__name__}: {e}",
                "conn_info": conn_info,
            }

    def download(self, oss_key: str, local_path: str) -> str:
        """
        从 OSS 下载文件到本地

        若 oss_key 为绝对本地路径（OSS 上传失败时的降级存储），
        则直接从共享卷复制文件，无需访问 OSS。

        Args:
            oss_key: OSS 对象键 (文件路径)，或本地绝对路径（降级模式）
            local_path: 本地保存路径

        Returns:
            本地文件路径

        Raises:
            StorageError: 下载失败
        """
        import shutil

        try:
            # 确保本地目录存在
            Path(local_path).parent.mkdir(parents=True, exist_ok=True)

            # 降级模式：oss_key 是本地绝对路径（API 上传 OSS 失败时保存的路径）
            if oss_key.startswith("/"):
                src = Path(oss_key)
                if not src.exists():
                    raise StorageError(
                        f"本地文件不存在（需共享卷挂载）: {oss_key}",
                    )
                shutil.copy2(str(src), local_path)
                logger.info("文件本地复制成功: %s → %s", oss_key, local_path)
                return local_path

            self._bucket.get_object_to_file(oss_key, local_path)
            logger.info("文件下载成功: %s → %s", oss_key, local_path)
            return local_path

        except oss2.exceptions.NoSuchKey as e:
            raise StorageError(
                f"OSS 文件不存在: {oss_key}",
                detail=str(e),
            ) from e
        except StorageError:
            raise
        except Exception as e:
            logger.error("OSS 下载异常: %s, %s", self._conn_info(), e)
            raise StorageError(
                f"OSS 下载失败: {oss_key} | {self._conn_info()}",
                detail=str(e),
            ) from e

    def upload(self, local_path: str, oss_key: str) -> str:
        """
        从本地上传文件到 OSS

        Args:
            local_path: 本地文件路径
            oss_key: OSS 目标对象键

        Returns:
            OSS 对象键

        Raises:
            StorageError: 上传失败
        """
        try:
            if not Path(local_path).exists():
                raise StorageError(f"本地文件不存在: {local_path}")

            self._bucket.put_object_from_file(oss_key, local_path)
            logger.info("文件上传成功: %s → %s", local_path, oss_key)
            return oss_key

        except StorageError:
            raise
        except Exception as e:
            logger.error("OSS 上传异常: %s, %s", self._conn_info(), e)
            raise StorageError(
                f"OSS 上传失败: {local_path} | {self._conn_info()}",
                detail=str(e),
            ) from e

    def generate_signed_url(
        self,
        oss_key: str,
        expires: int = 3600,
    ) -> str:
        """
        生成带签名的临时访问 URL

        Args:
            oss_key: OSS 对象键
            expires: URL 有效期 (秒)

        Returns:
            签名 URL
        """
        try:
            url = self._bucket.sign_url("GET", oss_key, expires)
            return url
        except Exception as e:
            logger.error("OSS 签名URL异常: %s, %s", self._conn_info(), e)
            raise StorageError(
                f"OSS 签名 URL 生成失败: {oss_key} | {self._conn_info()}",
                detail=str(e),
            ) from e
