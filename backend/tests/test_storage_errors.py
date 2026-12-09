"""Storage failure classification.

Regression cover for a real defect found against the configured bucket: every
probe answered 403 (dead/unauthorised credential), yet `object_exists` returned
`False` and `download_to_path` leaked the raw botocore text
`An error occurred (403) when calling the HeadObject operation: Forbidden`.
That conflated "you may not look" with "there is nothing there", so a project
render reported a media-readiness problem instead of an actionable storage
permission problem.
"""
from __future__ import annotations

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from app.core.exceptions import (
    AssetFileMissingError,
    StorageAccessDeniedError,
    StorageUnavailableError,
)
from app.services.storage import s3 as storage

KEY = "generations/user/projects/project/clips/clip.mp4"


def client_error(code: str, operation: str = "HeadObject") -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "nope"}}, operation)


class FakeClient:
    def __init__(self, exc: BaseException | None = None, size: int | None = 64):
        self.exc = exc
        self.size = size
        self.calls: list[str] = []

    def head_object(self, Bucket, Key):
        self.calls.append("head_object")
        if self.exc is not None:
            raise self.exc
        return {"ContentLength": self.size or 0}

    def download_file(self, Bucket, Key, Filename):
        self.calls.append("download_file")
        if self.exc is not None:
            raise self.exc

    def upload_file(self, Filename, Bucket, Key, ExtraArgs=None):
        self.calls.append("upload_file")
        if self.exc is not None:
            raise self.exc

    def put_object(self, Bucket, Key, Body, ContentType):
        self.calls.append("put_object")
        if self.exc is not None:
            raise self.exc
        return {}


@pytest.fixture()
def patch_client(monkeypatch):
    def apply(fake: FakeClient) -> FakeClient:
        monkeypatch.setattr(storage, "_client", fake)
        return fake

    return apply


@pytest.mark.parametrize("code", ["AccessDenied", "403", "InvalidAccessKeyId", "SignatureDoesNotMatch"])
def test_permission_failures_are_not_reported_as_missing(patch_client, code):
    patch_client(FakeClient(client_error(code)))
    with pytest.raises(StorageAccessDeniedError) as excinfo:
        storage.object_exists(KEY)
    assert excinfo.value.code == "STORAGE_ACCESS_DENIED"
    assert excinfo.value.details["s3_error"] == code


@pytest.mark.parametrize("code", ["NoSuchKey", "404", "NotFound"])
def test_genuinely_missing_objects_stay_missing(patch_client, code):
    patch_client(FakeClient(client_error(code)))
    assert storage.object_exists(KEY) is False
    assert storage.object_size(KEY) is None


def test_download_denial_raises_actionable_error_without_leaking_the_key(patch_client):
    patch_client(FakeClient(client_error("AccessDenied")))
    with pytest.raises(StorageAccessDeniedError) as excinfo:
        storage.download_to_path(KEY, "ignored.mp4")
    message = str(excinfo.value)
    assert "credentials" in message
    assert KEY not in message
    assert "HeadObject" not in message


def test_download_of_missing_object_raises_asset_file_missing(patch_client):
    patch_client(FakeClient(client_error("NoSuchKey")))
    with pytest.raises(AssetFileMissingError):
        storage.download_to_path(KEY, "ignored.mp4")


def test_upload_denial_on_put_and_multipart_paths(patch_client):
    patch_client(FakeClient(client_error("AccessDenied", "PutObject")))
    with pytest.raises(StorageAccessDeniedError):
        storage.upload_bytes(KEY, b"data", "video/mp4")
    with pytest.raises(StorageAccessDeniedError):
        storage.upload_from_path("ignored.mp4", KEY, "video/mp4")


def test_transport_failure_is_storage_unavailable(patch_client):
    patch_client(FakeClient(EndpointConnectionError(endpoint_url="https://example.invalid")))
    with pytest.raises(StorageUnavailableError):
        storage.object_exists(KEY)


def test_unexpected_s3_error_is_storage_unavailable(patch_client):
    patch_client(FakeClient(client_error("InternalError")))
    with pytest.raises(StorageUnavailableError) as excinfo:
        storage.download_to_path(KEY, "ignored.mp4")
    assert excinfo.value.details["s3_error"] == "InternalError"


def test_wrapped_upload_failure_is_classified(patch_client):
    """boto3's TransferManager wraps the ClientError; classification unwraps it."""
    from boto3.exceptions import S3UploadFailedError

    inner = client_error("AccessDenied", "PutObject")
    wrapped = S3UploadFailedError("upload failed")
    wrapped.__cause__ = inner
    patch_client(FakeClient(wrapped))
    with pytest.raises(StorageAccessDeniedError):
        storage.upload_from_path("ignored.mp4", KEY, "video/mp4")


def test_storage_preflight_reports_each_missing_iam_action(patch_client, capsys):
    from app.scripts import check_storage

    class DeniedClient(FakeClient):
        def list_objects_v2(self, **_kwargs):
            raise client_error("AccessDenied", "ListObjectsV2")

        def delete_object(self, **_kwargs):
            raise client_error("AccessDenied", "DeleteObject")

    patch_client(DeniedClient(client_error("AccessDenied")))
    assert check_storage.main([]) == 1
    err = capsys.readouterr().err
    for action in ("s3:ListBucket", "s3:PutObject", "s3:GetObject", "s3:DeleteObject"):
        assert action in err
    assert "Remedy" in err


def test_storage_preflight_passes_when_every_capability_works(patch_client, capsys):
    from app.scripts import check_storage

    class OkClient(FakeClient):
        def __init__(self, exc=None):
            super().__init__(exc)
            self.list_prefixes: list[str] = []

        def list_objects_v2(self, **kwargs):
            self.list_prefixes.append(kwargs.get("Prefix", ""))
            return {"Contents": []}

        def delete_object(self, **_kwargs):
            return {}

    client = OkClient(None)
    patch_client(client)
    assert check_storage.main([]) == 0
    assert "OK: object storage usable" in capsys.readouterr().out
    # The IAM policy grants ListBucket per prefix, so the preflight must not
    # issue an unrestricted list that the application is not supposed to need.
    assert client.list_prefixes == ["generations/", "library/", "previews/", "uploads/"]
