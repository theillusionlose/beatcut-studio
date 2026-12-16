"""S3 / Cloudflare R2 / MinIO object storage service with presigned URL support."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.config import Settings, get_settings


class StorageService:
    """Wrapper around boto3 S3 client supporting MinIO, Cloudflare R2, and AWS S3."""

    def __init__(self, settings: Settings | None = None) -> None:
        cfg = settings or get_settings()
        self.bucket = cfg.s3_bucket
        self.endpoint_url = cfg.s3_endpoint_url
        self._client = boto3.client(
            "s3",
            endpoint_url=cfg.s3_endpoint_url or None,
            aws_access_key_id=cfg.s3_access_key,
            aws_secret_access_key=cfg.s3_secret_key,
            region_name=cfg.s3_region,
            use_ssl=cfg.s3_use_ssl,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
            ),
        )

    def ensure_bucket(self) -> None:
        """Create the configured bucket if it does not already exist."""
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except ClientError:
            self._client.create_bucket(Bucket=self.bucket)

    def create_presigned_upload_url(
        self,
        key: str,
        content_type: str = "application/octet-stream",
        expires_in: int = 3600,
    ) -> str:
        """Generate a presigned HTTP PUT URL for direct client-to-storage upload."""
        return str(
            self._client.generate_presigned_url(
                ClientMethod="put_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": key,
                    "ContentType": content_type,
                },
                ExpiresIn=expires_in,
            )
        )

    def create_presigned_download_url(
        self,
        key: str,
        expires_in: int = 3600,
    ) -> str:
        """Generate a presigned HTTP GET URL for reading/downloading media."""
        return str(
            self._client.generate_presigned_url(
                ClientMethod="get_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": key,
                },
                ExpiresIn=expires_in,
            )
        )

    def head_object(self, key: str) -> dict[str, str | int]:
        """Inspect object metadata (etag, content_length, content_type)."""
        try:
            resp = self._client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"404", "NoSuchKey", "NotFound"}:
                raise FileNotFoundError(f"Object not found in storage: {key}") from exc
            raise
        return {
            "etag": str(resp.get("ETag", "")).strip('"'),
            "content_length": int(resp.get("ContentLength", 0)),
            "content_type": str(resp.get("ContentType", "")),
        }

    def object_exists(self, key: str) -> bool:
        """Return True if the object exists in the configured bucket."""
        try:
            self.head_object(key)
            return True
        except FileNotFoundError:
            return False

    def download_file(self, key: str, local_path: str | Path) -> Path:
        """Download an object from storage to ``local_path``."""
        dest = Path(local_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        self._client.download_file(self.bucket, key, str(dest))
        return dest

    def upload_file(
        self,
        local_path: str | Path,
        key: str,
        content_type: str | None = None,
    ) -> str:
        """Upload a local file to storage and return its ETag."""
        extra_args = {"ContentType": content_type} if content_type else None
        if extra_args:
            self._client.upload_file(str(local_path), self.bucket, key, ExtraArgs=extra_args)
        else:
            self._client.upload_file(str(local_path), self.bucket, key)
        meta = self.head_object(key)
        return str(meta["etag"])


@lru_cache(maxsize=1)
def get_storage() -> StorageService:
    """Return cached StorageService instance."""
    return StorageService()
