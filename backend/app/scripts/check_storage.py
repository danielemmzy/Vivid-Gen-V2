"""Fail-fast check that the object-storage credentials can do what V2 needs.

Usage (from `backend/`, on a host that can reach the bucket):

    python -m app.scripts.check_storage
    python -m app.scripts.check_storage --json

Exit code 0 means the configured principal can list the required prefixes and
can read, write, and delete objects under the V2 prefixes. Exit code 1 reports
the first failing capability with the IAM action it needs.

This exists because a valid-but-wrong credential (for example an SES sending
user reused as an S3 key) authenticates successfully and then answers 403 to
every request; without this check that only shows up as a failed render. No
secret, bucket name, key, or signed URL is printed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import settings
from app.core.exceptions import VividGenError
from app.services.storage import s3


def _error_code(exc: BaseException) -> str:
    if isinstance(exc, VividGenError):
        return str(exc.details.get("s3_error") or exc.code)
    if isinstance(exc, ClientError):
        return str(exc.response.get("Error", {}).get("Code", ""))
    return type(exc).__name__


def _probe(label: str, action: str, call) -> dict:
    try:
        call()
    except (BotoCoreError, ClientError, OSError, VividGenError) as exc:
        return {
            "capability": label,
            "ok": False,
            "iam_action": action,
            "error": _error_code(exc),
        }
    return {"capability": label, "ok": True, "iam_action": action, "error": None}


def check_storage() -> dict:
    probe_key = f"{settings.s3_input_prefix}/_storage_check/{os.urandom(6).hex()}.txt"
    bucket = settings.aws_s3_bucket_name
    # ListBucket is granted per prefix, not bucket-wide, so probe the prefixes
    # the application actually uses instead of an unrestricted list.
    prefixes = sorted(
        {
            f"{settings.s3_input_prefix}/",
            f"{settings.s3_output_prefix}/",
            "previews/",
            "library/",
        }
    )

    def list_prefixes() -> None:
        for prefix in prefixes:
            s3._client.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=1)

    results = [
        _probe("list_bucket", "s3:ListBucket", list_prefixes),

        _probe(
            "write_object",
            "s3:PutObject",
            lambda: s3.upload_bytes(probe_key, b"vivid-gen storage check", "text/plain"),
        ),
        _probe("read_object", "s3:GetObject", lambda: s3.object_exists(probe_key)),
        _probe(
            "delete_object",
            "s3:DeleteObject",
            lambda: s3._client.delete_object(Bucket=bucket, Key=probe_key),
        ),
    ]
    return {
        "ok": all(item["ok"] for item in results),
        "region": settings.aws_region,
        "cdn_configured": bool(
            settings.cdn_base_url
            and settings.cloudfront_key_pair_id
            and settings.cloudfront_private_key_path
        ),
        "capabilities": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)

    report = check_storage()
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    elif report["ok"]:
        print(f"OK: object storage usable in {report['region']}; CDN configured: {report['cdn_configured']}")
        for item in report["capabilities"]:
            print(f"- {item['capability']}: ok")
    else:
        print("OBJECT STORAGE NOT USABLE", file=sys.stderr)
        for item in report["capabilities"]:
            if item["ok"]:
                continue
            print(
                f"- {item['capability']}: {item['error']} (needs {item['iam_action']})",
                file=sys.stderr,
            )
        print(
            "Remedy: point AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY at a principal with "
            "s3:ListBucket limited to uploads/, generations/, previews/ and library/, plus "
            "s3:GetObject on those prefixes, s3:PutObject on uploads/, generations/ and "
            "previews/, and s3:DeleteObject on previews/.",
            file=sys.stderr,
        )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
