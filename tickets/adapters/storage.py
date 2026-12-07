"""
Storage adapter — file upload, deletion, and signed URL generation.

Protocol + two concrete implementations:
  - SupabaseStorageAdapter (production/dev with Supabase bucket)
  - LocalStorageAdapter (offline dev fallback)

Selected via settings.STORAGE_BACKEND ("supabase" | "local").
"""

from __future__ import annotations

import logging
import shutil
import time
import uuid
from pathlib import Path
from typing import Protocol, runtime_checkable

from django.conf import settings

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────
# Exceptions
# ─────────────────────────────────────────────────────────────────────


class StorageError(Exception):
    """Base exception for storage adapter failures."""


class FileTooLargeError(StorageError):
    """Raised when file exceeds ATTACHMENTS_MAX_BYTES."""

    def __init__(self, size: int, max_size: int):
        self.size = size
        self.max_size = max_size
        super().__init__(
            f"File size {size} bytes exceeds maximum {max_size} bytes."
        )


class DisallowedContentTypeError(StorageError):
    """Raised when content type is not in ATTACHMENTS_ALLOWED_CONTENT_TYPES."""

    def __init__(self, content_type: str):
        self.content_type = content_type
        super().__init__(
            f"Content type '{content_type}' is not allowed."
        )


# ─────────────────────────────────────────────────────────────────────
# Protocol
# ─────────────────────────────────────────────────────────────────────


@runtime_checkable
class StorageAdapter(Protocol):
    """Interface for file storage operations."""

    def upload(
        self,
        file_bytes: bytes,
        *,
        key_hint: str,
        content_type: str,
    ) -> str:
        """Upload file bytes and return the storage object key."""
        ...

    def delete(self, key: str) -> None:
        """Delete the object at the given key."""
        ...

    def get_signed_url(
        self,
        key: str,
        *,
        expires_seconds: int = 900,
    ) -> str:
        """Return a time-limited signed URL for the object."""
        ...


# ─────────────────────────────────────────────────────────────────────
# Guardrails (shared by all implementations)
# ─────────────────────────────────────────────────────────────────────


def _validate_upload(file_bytes: bytes, content_type: str) -> None:
    """Enforce size and content-type limits before any upload."""
    max_bytes: int = getattr(settings, "ATTACHMENTS_MAX_BYTES", 25 * 1024 * 1024)
    allowed: list[str] = getattr(settings, "ATTACHMENTS_ALLOWED_CONTENT_TYPES", [])

    if len(file_bytes) > max_bytes:
        raise FileTooLargeError(len(file_bytes), max_bytes)

    if allowed and content_type not in allowed:
        raise DisallowedContentTypeError(content_type)


# ─────────────────────────────────────────────────────────────────────
# Supabase implementation
# ─────────────────────────────────────────────────────────────────────


class SupabaseStorageAdapter:
    """Supabase Storage adapter using supabase-py SDK."""

    def __init__(self) -> None:
        from supabase import create_client

        url: str = getattr(settings, "SUPABASE_URL", "")
        key: str = getattr(settings, "SUPABASE_SERVICE_ROLE", "")
        self._bucket: str = getattr(settings, "SUPABASE_BUCKET", "ticket-attachments")
        self._client = create_client(url, key)
        logger.info("SupabaseStorageAdapter initialized (bucket=%s)", self._bucket)

    def upload(
        self,
        file_bytes: bytes,
        *,
        key_hint: str,
        content_type: str,
    ) -> str:
        # Caller validation errors — NOT retried
        _validate_upload(file_bytes, content_type)

        ext = Path(key_hint).suffix or ""
        object_key = f"{uuid.uuid4()}{ext}"

        max_attempts = 3
        delays = [0.5, 1.0, 2.0]

        for attempt in range(max_attempts):
            try:
                start = time.monotonic()
                self._client.storage.from_(self._bucket).upload(
                    path=object_key,
                    file=file_bytes,
                    file_options={"content-type": content_type},
                )
                elapsed = time.monotonic() - start
                logger.info(
                    "Uploaded %d bytes to %s (%.2fs, attempt %d)",
                    len(file_bytes), object_key, elapsed, attempt + 1,
                )
                return object_key
            except Exception as exc:
                if attempt < max_attempts - 1:
                    delay = delays[attempt]
                    logger.warning(
                        "Upload attempt %d failed (%s), retrying in %.1fs",
                        attempt + 1, exc, delay,
                    )
                    time.sleep(delay)
                else:
                    logger.error("Upload failed after %d attempts: %s", max_attempts, exc)
                    raise StorageError(
                        f"Upload failed after {max_attempts} attempts: {exc}"
                    ) from exc

    def delete(self, key: str) -> None:
        self._client.storage.from_(self._bucket).remove([key])
        logger.info("Deleted object %s", key)

    def get_signed_url(
        self,
        key: str,
        *,
        expires_seconds: int = 900,
    ) -> str:
        default_ttl: int = getattr(settings, "SIGNED_URL_TTL_SECONDS", 900)
        ttl = expires_seconds if expires_seconds != 900 else default_ttl
        result = self._client.storage.from_(self._bucket).create_signed_url(
            path=key,
            expires_in=ttl,
        )
        return result["signedURL"]


# ─────────────────────────────────────────────────────────────────────
# Local filesystem implementation (dev fallback)
# ─────────────────────────────────────────────────────────────────────


class LocalStorageAdapter:
    """Local filesystem storage for offline development."""

    def __init__(self) -> None:
        self._base_dir = Path(settings.BASE_DIR) / "media-dev"
        self._base_dir.mkdir(parents=True, exist_ok=True)
        logger.info("LocalStorageAdapter initialized (dir=%s)", self._base_dir)

    def upload(
        self,
        file_bytes: bytes,
        *,
        key_hint: str,
        content_type: str,
    ) -> str:
        _validate_upload(file_bytes, content_type)

        ext = Path(key_hint).suffix or ""
        object_key = f"{uuid.uuid4()}{ext}"
        dest = self._base_dir / object_key
        dest.write_bytes(file_bytes)

        logger.info("Local upload: %d bytes → %s", len(file_bytes), dest)
        return object_key

    def delete(self, key: str) -> None:
        target = self._base_dir / key
        if not target.resolve().is_relative_to(self._base_dir.resolve()):
            raise StorageError(
                f"Invalid key '{key}': path traversal outside storage directory."
            )
        if target.exists():
            target.unlink()
            logger.info("Local delete: %s", target)

    def get_signed_url(
        self,
        key: str,
        *,
        expires_seconds: int = 900,
    ) -> str:
        return f"file://{self._base_dir / key}"

    def cleanup(self) -> None:
        """Remove all files in the local storage directory (test helper)."""
        if self._base_dir.exists():
            shutil.rmtree(self._base_dir)
            self._base_dir.mkdir(parents=True, exist_ok=True)


# ─────────────────────────────────────────────────────────────────────
# Factory
# ─────────────────────────────────────────────────────────────────────


def get_storage_adapter() -> StorageAdapter:
    """Return the storage adapter based on settings.STORAGE_BACKEND."""
    backend: str = getattr(settings, "STORAGE_BACKEND", "supabase")

    if backend == "local":
        return LocalStorageAdapter()
    return SupabaseStorageAdapter()
