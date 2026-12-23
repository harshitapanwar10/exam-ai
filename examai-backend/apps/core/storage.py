"""File storage abstraction. Production = Supabase Storage (private bucket + signed URLs).

The Supabase service-role key is read from the environment and used only server-side.
"""
import logging
import os
from pathlib import Path
from urllib.parse import quote

import requests
from django.conf import settings

from .exceptions import ServiceUnavailable

log = logging.getLogger(__name__)


class StorageError(ServiceUnavailable):
    default_detail = "File storage is unavailable."
    default_code = "storage_error"


class StorageNotConfigured(StorageError):
    default_detail = "File storage is not set up on this server yet. The site owner must add SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY."
    default_code = "storage_not_configured"


class BaseStorage:
    def upload(self, path: str, data: bytes, content_type: str) -> str: raise NotImplementedError
    def download(self, path: str) -> bytes: raise NotImplementedError
    def signed_url(self, path: str, expires_in: int | None = None) -> str: raise NotImplementedError
    def delete(self, path: str) -> None: raise NotImplementedError
    def exists(self, path: str) -> bool: raise NotImplementedError


class SupabaseStorage(BaseStorage):
    def __init__(self):
        self.base = settings.SUPABASE_URL.rstrip("/")
        self.bucket = settings.SUPABASE_STORAGE_BUCKET
        key = (settings.SUPABASE_SERVICE_ROLE_KEY or "").strip().strip("\"'")
        if not (self.base and key):
            raise StorageNotConfigured()
        # Legacy keys are JWTs (start with "eyJ") and go in both headers. The NEW secret keys ("sb_secret_...") are not JWTs:
        # Supabase says to send them ONLY in the `apikey` header; as a Bearer token the Storage API rejects them with 400.
        self.headers = {"apikey": key} if not key.startswith("eyJ") else {"Authorization": f"Bearer {key}", "apikey": key}

    def _obj(self, path):
        return f"{self.base}/storage/v1/object/{self.bucket}/{quote(path)}"

    @staticmethod
    def _reason(resp):
        """Supabase's own error text (it never contains our key) so the cause is visible in logs and in the message."""
        try:
            body = resp.json()
            return str(body.get("message") or body.get("error") or body)[:200]
        except ValueError:
            return (resp.text or "")[:200]

    def _check(self, resp, what):
        if resp.status_code >= 400:
            reason = self._reason(resp)
            log.error("Supabase storage %s failed: HTTP %s | bucket=%s | reason=%s | body=%s",
                      what, resp.status_code, self.bucket, reason, (resp.text or "")[:500])
            low = reason.lower()
            if "bucket not found" in low:
                hint = f"the bucket '{self.bucket}' does not exist in Supabase"
            elif "jws" in low or "jwt" in low or "invalid api key" in low or resp.status_code in (401, 403):
                hint = "Supabase rejected the secret key (check SUPABASE_SERVICE_ROLE_KEY and that it belongs to this project)"
            elif "mime" in low or "not supported" in low:
                hint = "the bucket does not allow this file type"
            elif "size" in low or resp.status_code == 413:
                hint = "the file is larger than the bucket's size limit"
            else:
                hint = reason or "unknown reason"
            raise StorageError(f"Storage {what} failed ({resp.status_code}): {hint}.")
        return resp

    def ensure_bucket(self):
        """Create the PRIVATE bucket if it is missing (needs the secret key). Never makes a bucket public."""
        r = requests.post(f"{self.base}/storage/v1/bucket", headers=self.headers, timeout=20,
                          json={"id": self.bucket, "name": self.bucket, "public": False, "file_size_limit": 26214400})
        if r.status_code >= 400 and "already exists" not in self._reason(r).lower() and "duplicate" not in self._reason(r).lower():
            log.error("Supabase could not create bucket %s: HTTP %s %s", self.bucket, r.status_code, self._reason(r))
            return False
        log.warning("Supabase bucket '%s' was missing and has been created (private).", self.bucket)
        return True

    def upload(self, path, data, content_type):
        def post():
            return requests.post(self._obj(path), data=data, timeout=60,
                                 headers={**self.headers, "Content-Type": content_type, "x-upsert": "true"})
        r = post()
        if r.status_code >= 400 and "bucket not found" in self._reason(r).lower() and self.ensure_bucket():
            r = post()
        self._check(r, "upload")
        return path

    def download(self, path):
        return self._check(requests.get(self._obj(path), headers=self.headers, timeout=60), "download").content

    def signed_url(self, path, expires_in=None):
        ttl = expires_in or settings.SIGNED_URL_TTL_SECONDS
        r = requests.post(f"{self.base}/storage/v1/object/sign/{self.bucket}/{quote(path)}",
                          json={"expiresIn": ttl}, headers=self.headers, timeout=20)
        self._check(r, "sign")
        return f"{self.base}/storage/v1{r.json()['signedURL']}"

    def delete(self, path):
        self._check(requests.delete(self._obj(path), headers=self.headers, timeout=30), "delete")

    def exists(self, path):
        return requests.head(self._obj(path), headers=self.headers, timeout=20).status_code == 200


class LocalStorage(BaseStorage):
    """Development only (prod settings refuse it): files live on local disk."""

    def __init__(self):
        self.root = Path(settings.LOCAL_STORAGE_ROOT)

    def _p(self, path):
        full = (self.root / path).resolve()
        if self.root.resolve() not in full.parents:
            raise StorageError("Invalid storage path.")
        return full

    def upload(self, path, data, content_type):
        p = self._p(path); p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(data); return path

    def download(self, path):
        return self._p(path).read_bytes()

    def signed_url(self, path, expires_in=None):
        return f"file://{self._p(path)}"

    def delete(self, path):
        self._p(path).unlink(missing_ok=True)

    def exists(self, path):
        return self._p(path).exists()


class MemoryStorage(BaseStorage):
    """Used by the test-suite; process-local dict."""
    _files: dict = {}

    def upload(self, path, data, content_type):
        self._files[path] = data; return path

    def download(self, path):
        try: return self._files[path]
        except KeyError: raise StorageError("File not found in storage.")

    def signed_url(self, path, expires_in=None):
        return f"memory://{path}?expires={expires_in or settings.SIGNED_URL_TTL_SECONDS}"

    def delete(self, path):
        self._files.pop(path, None)

    def exists(self, path):
        return path in self._files


def get_storage() -> BaseStorage:
    backend = settings.STORAGE_BACKEND
    if backend == "supabase": return SupabaseStorage()
    if backend == "local": return LocalStorage()
    if backend == "memory": return MemoryStorage()
    raise StorageError(f"Unknown STORAGE_BACKEND '{backend}'.")
