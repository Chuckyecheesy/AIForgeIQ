"""Document-byte storage boundary (policy 5): an object key in, bytes out.

V0 wrote every upload to ``UPLOAD_DIR/<key>`` with ``pathlib`` at each call
site. V1.0 needs the same keys in a private S3 bucket, and policy 5 says that is
a migration rather than a rewrite — so business logic now names an *object key*
and asks a ``Storage`` for the bytes, and which backend serves it is a settings
decision: ``S3_BUCKET`` set means S3, unset keeps ``UPLOAD_DIR`` (V0, the whole
test suite, and the ``LLM_PROFILE=off`` path stay local and AWS-free).

Two rules this module enforces identically on both backends, because both are
AT-018 properties rather than S3 trivia:

- a key is relative and stays under the root or bucket prefix: a leading ``/``,
  a backslash, a drive letter or any ``..`` segment is refused, so a guessed key
  cannot climb out of its tenant prefix (D-076) and onto another manufacturer's
  object;
- a missing object is ``FileNotFoundError`` whichever backend answered, so the
  ingestion path's "storage read error" branch is one branch, not two.

Nothing here decides *who* may read a key. That stays tenancy's job: the key is
tenant-prefixed and the row that names it is already scoped (D-061, D-076).
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Protocol


class StorageError(RuntimeError):
    """A backend failed for a reason other than the object being absent."""


class Storage(Protocol):
    """The three operations the application needs, and one setup hook."""

    backend: str

    def prepare(self) -> None:
        """Create or validate whatever the backend needs before first write."""

    def read(self, key: str) -> bytes: ...

    def write(self, key: str, payload: bytes) -> None: ...

    def delete(self, key: str) -> None: ...

    def exists(self, key: str) -> bool: ...


def _checked_key(key: str) -> str:
    """Normalize and validate an object key, or raise ``ValueError``.

    Keys are produced by the application (``{tenant}/{version_id}_{filename}``
    and ``research/{tenant}/…``), so a key that fails this check is a bug or a
    forged value — never something to "fix up" into a valid path.
    """
    raw = (key or "").strip()
    if not raw:
        raise ValueError("storage key is empty")
    if raw.startswith("/") or "\\" in raw or ":" in raw:
        raise ValueError(f"storage key must be a relative posix key: {key!r}")
    parts = PurePosixPath(raw).parts
    if any(part in ("..", ".") for part in parts):
        raise ValueError(f"storage key must not traverse: {key!r}")
    return raw


class LocalStorage:
    """V0 behaviour: a directory tree under ``UPLOAD_DIR``."""

    backend = "local"

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def prepare(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self.root / _checked_key(key)

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def write(self, key: str, payload: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink()
        except FileNotFoundError:
            return

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()


class S3Storage:
    """V1.0: one private bucket, SSE-S3 on every write, keys as stored.

    ``boto3`` is imported on first use rather than at module import so the local
    path (and the test suite) never pays for the AWS SDK.
    """

    backend = "s3"

    def __init__(self, bucket: str, region: str | None = None) -> None:
        if not bucket:
            raise ValueError("S3 bucket name is required")
        self.bucket = bucket
        self.region = region or None
        self._client = None

    @property
    def client(self):
        if self._client is None:
            import boto3

            # Credentials come from the function's execution role; nothing in
            # this module reads a key from the environment or a file.
            self._client = boto3.client("s3", region_name=self.region)
        return self._client

    def prepare(self) -> None:
        """Nothing to create: the bucket is provisioned by the deployment."""

    def presign_put(self, key: str, *, expires_in: int = 900) -> str:
        """A time-limited PUT URL for one object key (the browser uploads here).

        Signing no content type keeps the client's header out of the signature,
        which is the usual source of a ``SignatureDoesNotMatch`` 403. Encryption
        still applies: the bucket's default SSE-S3 encrypts an object written by
        a presigned PUT as well.
        """
        from botocore.exceptions import ClientError

        try:
            return self.client.generate_presigned_url(
                "put_object",
                Params={"Bucket": self.bucket, "Key": _checked_key(key)},
                ExpiresIn=int(expires_in),
            )
        except ClientError as exc:  # pragma: no cover - signing is local
            raise StorageError(f"s3 presign failed for {key}: {exc}") from exc

    def read(self, key: str) -> bytes:
        key = _checked_key(key)
        from botocore.exceptions import ClientError

        try:
            body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
            return body.read()
        except ClientError as exc:
            if _is_missing(exc):
                raise FileNotFoundError(key) from exc
            raise StorageError(f"s3 read failed for {key}: {exc}") from exc

    def write(self, key: str, payload: bytes) -> None:
        key = _checked_key(key)
        from botocore.exceptions import ClientError

        try:
            # SSE-S3 explicitly on every object: the bucket default also
            # encrypts, and this keeps an object encrypted even if the bucket
            # policy is later loosened (AT-018).
            self.client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=payload,
                ServerSideEncryption="AES256",
            )
        except ClientError as exc:
            raise StorageError(f"s3 write failed for {key}: {exc}") from exc

    def delete(self, key: str) -> None:
        key = _checked_key(key)
        from botocore.exceptions import ClientError

        try:
            # S3 DELETE is idempotent: a missing key is a success, which is what
            # the caller means by "discard these bytes".
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            raise StorageError(f"s3 delete failed for {key}: {exc}") from exc

    def exists(self, key: str) -> bool:
        key = _checked_key(key)
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError as exc:
            if _is_missing(exc):
                return False
            raise StorageError(f"s3 stat failed for {key}: {exc}") from exc


def _is_missing(exc) -> bool:
    """True when a ``ClientError`` means "no such object"."""
    error = getattr(exc, "response", {}).get("Error") or {}
    return str(error.get("Code")) in {"NoSuchKey", "NotFound", "404"}


def build_storage(settings) -> Storage:
    """The deployment's storage backend: S3 when configured, else ``UPLOAD_DIR``."""
    if getattr(settings, "s3_bucket", None):
        return S3Storage(settings.s3_bucket, region=settings.s3_region)
    return LocalStorage(settings.upload_dir)
