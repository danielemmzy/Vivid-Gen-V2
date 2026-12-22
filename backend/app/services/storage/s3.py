"""S3 presigned URL issuance, with an optional CloudFront signed-URL path
for downloads. The architecture review correctly flagged that
`cdn_base_url` existed in settings but the signing path was an unfilled
`pass` — this implements it for real: when CLOUDFRONT_KEY_PAIR_ID and
CLOUDFRONT_PRIVATE_KEY_PATH are set, downloads are signed CloudFront URLs
served from a private S3 origin (never a public-read bucket); otherwise it
falls back to a direct S3 presigned URL, which is what every environment
without a CDN provisioned yet (local dev, early staging) should use."""
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path, PurePosixPath
import re
import shutil
from time import time
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    NoCredentialsError,
)
from botocore.exceptions import (
    ConnectionError as BotoConnectionError,
)
from botocore.signers import CloudFrontSigner

from app.core.config import settings
from app.core.exceptions import (
    AssetFileMissingError,
    StorageAccessDeniedError,
    StorageUnavailableError,
    VividGenError,
)

def _new_client():
    return boto3.client(
        "s3", region_name=settings.aws_region, aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key, config=Config(signature_version="s3v4"),
    )


# Synthetic staging mode must never construct or call an AWS client. The
# client is therefore lazy and refused outright while that mode is active.
_client = None if settings.synthetic_external_effects_active else _new_client()


def _get_client():
    global _client
    if settings.synthetic_external_effects_active:
        raise RuntimeError("AWS S3 access is disabled by synthetic external-effects mode")
    if _client is None:
        _client = _new_client()
    return _client


def _synthetic_root() -> Path:
    root = Path(settings.synthetic_storage_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _synthetic_path(key: str) -> Path:
    if not key or key.startswith("/") or "\\" in key:
        raise VividGenError("Object key is invalid", details={"key": key})
    parts = PurePosixPath(key).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise VividGenError("Object key is invalid", details={"key": key})
    if not key.startswith(
        (f"{settings.s3_input_prefix}/", f"{settings.s3_output_prefix}/", "previews/")
    ):
        raise VividGenError("Object key is outside the V2 storage prefixes", details={"key": key})
    root = _synthetic_root()
    candidate = root.joinpath(*parts).resolve()
    if root != candidate and root not in candidate.parents:
        raise VividGenError("Object key escapes the synthetic storage root", details={"key": key})
    return candidate


def _synthetic_url(key: str) -> str:
    # Deliberately not fetchable: synthetic mode proves the pipeline and the
    # persisted record, and must not imply that a public URL exists.
    return f"vividgen-synthetic://{settings.aws_s3_bucket_name}/{key}"

# S3 answers "you may not look" and "there is nothing there" with different
# codes; conflating them is what made a dead credential surface as
# "media not found" / "scene not ready to render". Classify once, here.
_MISSING_CODES = frozenset({"NoSuchKey", "NoSuchBucket", "404", "NotFound"})
_DENIED_CODES = frozenset({
    "AccessDenied",
    "403",
    "AllAccessDisabled",
    "ExpiredToken",
    "InvalidAccessKeyId",
    "InvalidToken",
    "RequestTimeTooSkewed",
    "SignatureDoesNotMatch",
    "TokenRefreshRequired",
})


def _client_error(exc: BaseException) -> ClientError | None:
    """Find the ClientError behind boto3 helpers that wrap it.

    `upload_file`/`download_file` raise `S3UploadFailedError`/`S3DownloadFailedError`
    with the original ClientError chained, so classification has to unwrap.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, ClientError):
            return current
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return None


def _error_code(exc: BaseException) -> str:
    client_error = _client_error(exc)
    if client_error is None:
        return ""
    return str(client_error.response.get("Error", {}).get("Code", ""))


def raise_for_storage_error(exc: BaseException, *, key: str, action: str) -> None:
    """Translate a boto3 failure into an actionable, classifiable domain error.

    `action` is the user-facing verb ("read", "write", "delete") and never
    includes the storage key in the message, so no object path leaks into job
    error strings or API responses.
    """
    if _client_error(exc) is None and not isinstance(exc, (BotoCoreError, ClientError, OSError)):
        raise exc
    code = _error_code(exc)
    if code in _MISSING_CODES:
        raise AssetFileMissingError(
            f"This media file is no longer available in object storage ({action}).",
            details={"reason": "missing_object", "action": action, "key": key},
        ) from exc
    if code in _DENIED_CODES:
        raise StorageAccessDeniedError(
            "Object storage denied access to this media. Check the storage "
            "credentials, bucket policy, and object prefix permissions.",
            details={"reason": "access_denied", "action": action, "key": key, "s3_error": code},
        ) from exc
    if isinstance(exc, NoCredentialsError) or (
        isinstance(exc, BotoConnectionError) and not isinstance(exc, ClientError)
    ):
        raise StorageUnavailableError(
            "Object storage is unreachable or unconfigured. Check the storage "
            "credentials and endpoint configuration.",
            details={"reason": "storage_unavailable", "action": action, "key": key},
        ) from exc
    if code:
        raise StorageUnavailableError(
            f"Object storage failed while trying to {action} this media (S3 {code}).",
            details={"reason": "storage_error", "action": action, "key": key, "s3_error": code},
        ) from exc
    raise exc

_cloudfront_signer: CloudFrontSigner | None = None


@lru_cache(maxsize=1)
def _cloudfront_private_key():
    """Parse the CloudFront PEM once per process, not once per signature.

    The signer callable is consulted for *every* signed URL, and the previous
    implementation re-opened and re-parsed the key file each time — a list
    response that presigns one URL per row paid that cost per row.
    """
    from cryptography.hazmat.primitives import serialization

    with open(settings.cloudfront_private_key_path, "rb") as key_file:  # type: ignore[arg-type]
        return serialization.load_pem_private_key(key_file.read(), password=None)


def _rsa_signer(message: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    return _cloudfront_private_key().sign(message, padding.PKCS1v15(), hashes.SHA1())  # noqa: S303 - CloudFront requires SHA1 for this signature


def _get_cloudfront_signer() -> CloudFrontSigner:
    global _cloudfront_signer
    if _cloudfront_signer is None:
        _cloudfront_signer = CloudFrontSigner(settings.cloudfront_key_pair_id, _rsa_signer)
    return _cloudfront_signer


def presign_upload(content_type: str, extension: str, purpose: str, *, object_key: str | None = None) -> tuple[str, str]:
    safe_ext = extension.strip(".").lower()[:10]
    key = object_key or f"{settings.s3_input_prefix}/{purpose}/{uuid4().hex}.{safe_ext}"
    if settings.synthetic_external_effects_active:
        return _synthetic_url(key), key
    url = _get_client().generate_presigned_url(
        "put_object",
        Params={"Bucket": settings.aws_s3_bucket_name, "Key": key, "ContentType": content_type},
        ExpiresIn=settings.s3_presigned_ttl_seconds,
    )
    return url, key


_PRESIGN_BUCKET_SECONDS = 30


def presign_download(key: str, expires: int = 900) -> str:
    # A project page that polls every few seconds asks for signatures on the
    # same keys again and again. Signing is pure CPU (measured ~2.4 ms per
    # URL, and 2 URLs per shot), so reuse a signature for a short bucket
    # instead of recomputing it. The URL still expires no later than the
    # requested `expires` (at most one bucket earlier), and only for keys that
    # are already scoped to a single user or to public catalog media.
    if expires > _PRESIGN_BUCKET_SECONDS:
        return _presign_cached(key, expires, int(time() // _PRESIGN_BUCKET_SECONDS))
    return _presign_uncached(key, expires)


def presign_attachment_download(key: str, filename: str, expires: int = 300) -> str:
    """Issue a short-lived private S3 URL that asks the browser to download.

    CloudFront's current signed-URL configuration does not support a per-file
    Content-Disposition override, so this uses the same private S3 origin
    directly. No object is read or mutated while signing the URL.
    """
    safe_filename = re.sub(r"[^A-Za-z0-9._-]", "_", filename.rsplit("/", 1)[-1])[:128]
    if not safe_filename or safe_filename in {".", ".."}:
        safe_filename = "vivid-generation-output"
    if settings.synthetic_external_effects_active:
        return _synthetic_url(key)
    return _get_client().generate_presigned_url(
        "get_object",
        Params={
            "Bucket": settings.aws_s3_bucket_name,
            "Key": key,
            "ResponseContentDisposition": f'attachment; filename="{safe_filename}"',
        },
        ExpiresIn=expires,
    )


@lru_cache(maxsize=4096)
def _presign_cached(key: str, expires: int, bucket: int) -> str:
    # `bucket` is only part of the cache key; signing itself uses the current
    # time, exactly like the uncached path.
    return _presign_uncached(key, expires)


def _presign_uncached(key: str, expires: int) -> str:
    if settings.synthetic_external_effects_active:
        return _synthetic_url(key)
    if settings.cdn_base_url and settings.cloudfront_key_pair_id and settings.cloudfront_private_key_path:
        url = f"{settings.cdn_base_url.rstrip('/')}/{key}"
        expire_at = datetime.utcnow() + timedelta(seconds=expires)
        return _get_cloudfront_signer().generate_presigned_url(url, date_less_than=expire_at)
    # No CDN provisioned yet — fall back to a direct, still-private S3
    # presigned URL. This is a legitimate steady state for local dev/early
    # staging, not a broken CDN; see the architecture plan's Phase 10 for
    # when to provision CloudFront in front of the (still-private) bucket.
    return _get_client().generate_presigned_url(
        "get_object", Params={"Bucket": settings.aws_s3_bucket_name, "Key": key}, ExpiresIn=expires
    )


def object_exists(key: str) -> bool:
    """Whether the object exists.

    A permission failure is *not* "missing": it raises
    `StorageAccessDeniedError` so callers cannot report a credential or bucket
    policy problem as a missing file.
    """
    if settings.synthetic_external_effects_active:
        return _synthetic_path(key).is_file()
    try:
        _get_client().head_object(Bucket=settings.aws_s3_bucket_name, Key=key)
        return True
    except Exception as exc:  # noqa: BLE001 - boto3 raises many transport/API types
        if _error_code(exc) in _MISSING_CODES:
            return False
        raise_for_storage_error(exc, key=key, action="read")
        return False  # pragma: no cover - raise_for_storage_error always raises here


def object_size(key: str) -> int | None:
    """Size in bytes, or None when the object is missing/unreadable.

    Used by `POST /projects/{id}/assets` to enforce `max_upload_bytes` before
    a user-uploaded music bed can be referenced by the editor. A permission
    failure raises rather than reporting "no size", for the same reason as
    `object_exists`.
    """
    if settings.synthetic_external_effects_active:
        path = _synthetic_path(key)
        return path.stat().st_size if path.is_file() else None
    try:
        head = _get_client().head_object(Bucket=settings.aws_s3_bucket_name, Key=key)
    except Exception as exc:  # noqa: BLE001 - see object_exists
        if _error_code(exc) in _MISSING_CODES:
            return None
        raise_for_storage_error(exc, key=key, action="read")
        return None  # pragma: no cover
    size = head.get("ContentLength")
    return int(size) if size is not None else None


def object_prefix(key: str, *, bytes_to_read: int = 64) -> bytes | None:
    """Read a bounded prefix for format validation without downloading media."""
    if bytes_to_read < 1 or bytes_to_read > 4096:
        raise ValueError("bytes_to_read must be between 1 and 4096")
    if settings.synthetic_external_effects_active:
        path = _synthetic_path(key)
        if not path.is_file():
            return None
        with path.open("rb") as handle:
            return handle.read(bytes_to_read)
    try:
        response = _get_client().get_object(
            Bucket=settings.aws_s3_bucket_name,
            Key=key,
            Range=f"bytes=0-{bytes_to_read - 1}",
        )
    except Exception as exc:  # noqa: BLE001 - see object_exists
        if _error_code(exc) in _MISSING_CODES:
            return None
        raise_for_storage_error(exc, key=key, action="read")
        return None  # pragma: no cover
    body = response.get("Body")
    if body is None:
        return None
    try:
        return body.read(bytes_to_read)
    finally:
        body.close()


def upload_bytes(key: str, data: bytes, content_type: str) -> None:
    if settings.synthetic_external_effects_active:
        destination = _synthetic_path(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(f"{destination.name}.{uuid4().hex}.tmp")
        temporary.write_bytes(data)
        temporary.replace(destination)
        return
    try:
        _get_client().put_object(Bucket=settings.aws_s3_bucket_name, Key=key, Body=data, ContentType=content_type)
    except Exception as exc:  # noqa: BLE001 - see object_exists
        raise_for_storage_error(exc, key=key, action="write")


class DownloadTooLargeError(VividGenError):
    """Raised by download_to_path when the object exceeds
    settings.max_upload_bytes — see that function's docstring for why
    this check lives here rather than at upload time."""
    http_status = 413
    code = "FILE_TOO_LARGE"


def download_to_path(key: str, local_path: str) -> None:
    """`max_upload_bytes` was declared in settings but never actually
    enforced anywhere (a real gap — presigned PUT URLs have no built-in
    server-side size limit unless you switch to presigned POST with
    policy conditions, which is a bigger change than this pass makes).
    This is the pragmatic fix: check the object's real size via S3's own
    metadata before pulling it, so an oversized file gets rejected here —
    the one place every workflow that processes an uploaded/referenced
    file already goes through — rather than silently processing
    something arbitrarily large."""
    if settings.synthetic_external_effects_active:
        source = _synthetic_path(key)
        if not source.is_file():
            raise AssetFileMissingError(
                "This media file is no longer available in object storage (read).",
                details={"reason": "missing_object", "action": "read", "key": key},
            )
        size = source.stat().st_size
        if size > settings.max_upload_bytes:
            raise DownloadTooLargeError(
                f"This file is too large to process ({size} bytes, limit is {settings.max_upload_bytes})",
                details={"key": key, "size": size, "limit": settings.max_upload_bytes},
            )
        with source.open("rb") as src, open(local_path, "xb") as dest:
            shutil.copyfileobj(src, dest)
        return
    head = object_size(key)
    if head is None:
        raise AssetFileMissingError(
            "This media file is no longer available in object storage (read).",
            details={"reason": "missing_object", "action": "read", "key": key},
        )
    size = head
    if size > settings.max_upload_bytes:
        raise DownloadTooLargeError(
            f"This file is too large to process ({size} bytes, limit is {settings.max_upload_bytes})",
            details={"key": key, "size": size, "limit": settings.max_upload_bytes},
        )
    try:
        _get_client().download_file(settings.aws_s3_bucket_name, key, local_path)
    except Exception as exc:  # noqa: BLE001 - boto3 raises many transport/API types
        raise_for_storage_error(exc, key=key, action="read")


def upload_from_path(local_path: str, key: str, content_type: str) -> None:
    if settings.synthetic_external_effects_active:
        destination = _synthetic_path(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(local_path, destination)
        return
    try:
        _get_client().upload_file(local_path, settings.aws_s3_bucket_name, key, ExtraArgs={"ContentType": content_type})
    except Exception as exc:  # noqa: BLE001 - see object_exists
        raise_for_storage_error(exc, key=key, action="write")


def delete_object(key: str) -> None:
    """Delete only V2-owned input/output objects.

    The caller still needs the narrow ``s3:DeleteObject`` permission. An
    AccessDenied response is intentionally propagated so cleanup cannot report
    success while leaving an orphan behind.
    """
    allowed_prefixes = (
        f"{settings.s3_input_prefix}/",
        f"{settings.s3_output_prefix}/",
        "previews/",
    )
    if not key.startswith(allowed_prefixes):
        raise VividGenError("Object key is outside the V2 storage prefixes", details={"key": key})
    if settings.synthetic_external_effects_active:
        _synthetic_path(key).unlink(missing_ok=True)
        return
    try:
        _get_client().delete_object(Bucket=settings.aws_s3_bucket_name, Key=key)
    except Exception as exc:  # noqa: BLE001 - see object_exists
        raise_for_storage_error(exc, key=key, action="delete")
