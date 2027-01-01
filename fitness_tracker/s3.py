"""The few calls of the S3 protocol that the backup needs (0007), signed with
AWS Signature Version 4. Backblaze B2 offers this protocol, and so does the test
storage of the pipeline. Standard library only: it runs with the Python of the
server. Nothing here deletes."""

import base64
import hashlib
import hmac
import http.client
import os
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit

# One try more than there are waits (HOST-15). The tests shorten the waits.
WAITS = (10, 30, 90)
# For one step of a transfer, not for all of it: the caller limits the whole run.
TIMEOUT_SECONDS = 60


class StorageError(Exception):
    """With a message that holds no key and no address with a secret."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would take the signature, or the ping, to another address."""

    def redirect_request(self, *args: object) -> None:
        return None


_OPENER = urllib.request.build_opener(NoRedirect)


def open_url(
    request: urllib.request.Request, timeout: float
) -> http.client.HTTPResponse:
    response: http.client.HTTPResponse = _OPENER.open(request, timeout=timeout)
    return response


def with_retries[T](action: Callable[[], T]) -> T:
    """Tries again after errors of the network or of the server (HOST-15)."""
    factor = float(os.environ.get("BACKUP_WAIT_FACTOR", "1"))
    for wait in (*WAITS, None):
        try:
            return action()
        except urllib.error.HTTPError as error:
            if error.code < 500 and error.code not in (408, 429):
                raise
            if wait is None:
                raise
        except (OSError, http.client.HTTPException):
            if wait is None:
                raise
        print(f"No connection or no answer, trying again in {wait} seconds ...")
        time.sleep(wait * factor)
    raise AssertionError("not reached")


@dataclass(frozen=True)
class Version:
    """One stored upload. A later upload of the same name, or a "hide", leaves it
    in place."""

    bucket: str
    name: str
    version_id: str
    size: int
    # When the storage took the upload. The name is chosen by whoever uploads.
    uploaded: datetime


def _encode(text: str) -> str:
    return quote(text, safe="-_.~")


def _sign(key: bytes, text: str) -> bytes:
    return hmac.new(key, text.encode(), hashlib.sha256).digest()


class Storage:
    def __init__(self, endpoint: str, key_id: str, key: str) -> None:
        parts = urlsplit(endpoint)
        self.base = f"{parts.scheme}://{parts.netloc}"
        self.host = parts.netloc
        labels = (parts.hostname or "").split(".")
        # Backblaze names the region in the address: s3.<region>.backblazeb2.com.
        backblaze = labels[0] == "s3" and labels[-2:] == ["backblazeb2", "com"]
        self.region = labels[1] if backblaze else "us-east-1"
        self.key_id = key_id
        self.key = key

    def request(
        self,
        method: str,
        path: str,
        query: dict[str, str],
        body: bytes = b"",
        extra: dict[str, str] | None = None,
    ) -> urllib.request.Request:
        """A signed request. `extra`: further headers, used by the tests."""
        now = datetime.now(UTC)
        stamp = now.strftime("%Y%m%dT%H%M%SZ")
        day = stamp[:8]
        path = quote(path, safe="/-_.~")
        pairs = sorted((_encode(k), _encode(v)) for k, v in query.items())
        query_text = "&".join(f"{k}={v}" for k, v in pairs)
        body_hash = hashlib.sha256(body).hexdigest()
        headers = {
            "host": self.host,
            "x-amz-content-sha256": body_hash,
            "x-amz-date": stamp,
            **(extra or {}),
        }
        if method == "PUT":
            # Asked for when the bucket locks new files.
            md5 = hashlib.md5(body, usedforsecurity=False).digest()
            headers["content-md5"] = base64.b64encode(md5).decode()
        names = ";".join(sorted(headers))
        canonical = "\n".join(
            [
                method,
                path,
                query_text,
                "".join(f"{name}:{headers[name]}\n" for name in sorted(headers)),
                names,
                body_hash,
            ]
        )
        scope = f"{day}/{self.region}/s3/aws4_request"
        to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                stamp,
                scope,
                hashlib.sha256(canonical.encode()).hexdigest(),
            ]
        )
        key = f"AWS4{self.key}".encode()
        for part in (day, self.region, "s3", "aws4_request"):
            key = _sign(key, part)
        headers["authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self.key_id}/{scope}, "
            f"SignedHeaders={names}, Signature={_sign(key, to_sign).hex()}"
        )
        if method == "PUT":
            headers["content-type"] = "application/octet-stream"
        url = f"{self.base}{path}" + (f"?{query_text}" if query_text else "")
        data = body if method == "PUT" else None
        return urllib.request.Request(url, data=data, headers=headers, method=method)

    def _call(
        self,
        what: str,
        method: str,
        path: str,
        query: dict[str, str],
        body: bytes = b"",
    ) -> tuple[http.client.HTTPMessage, bytes]:
        def once() -> tuple[http.client.HTTPMessage, bytes]:
            # Signed anew for each try: a signature is valid for some minutes.
            request = self.request(method, path, query, body)
            with open_url(request, TIMEOUT_SECONDS) as response:
                return response.headers, response.read()

        try:
            return with_retries(once)
        except urllib.error.HTTPError as error:
            raise StorageError(
                f"The storage refused to {what}: {error.code} {_code(error)}"
            ) from None
        except (OSError, http.client.HTTPException) as error:
            reason = getattr(error, "reason", error)
            raise StorageError(
                f"The storage cannot be reached to {what}: {reason}"
            ) from None

    def put(self, bucket: str, name: str, data: bytes) -> str:
        """Returns the id of the new version."""
        headers, _ = self._call("store the file", "PUT", f"/{bucket}/{name}", {}, data)
        version_id = headers.get("x-amz-version-id")
        if not version_id:
            raise StorageError(
                f"The bucket {bucket} keeps no versions: it needs Object Lock."
            )
        return version_id

    def versions(self, bucket: str, prefix: str) -> list[Version]:
        """Every stored version, also hidden ones and ones with a newer file of
        the same name. The markers of hiding hold no data and are left out."""
        found: list[Version] = []
        query = {"versions": "", "prefix": prefix}
        while True:
            _, text = self._call("list the files", "GET", f"/{bucket}", query)
            root = _xml(text)
            # Another page, such as of a hotel network, is not an empty bucket.
            if root.tag.rpartition("}")[2] != "ListVersionsResult":
                raise StorageError(UNREADABLE)
            for entry in root.findall("{*}Version"):
                found.append(
                    Version(
                        bucket,
                        entry.findtext("{*}Key", ""),
                        entry.findtext("{*}VersionId", ""),
                        _size(entry.findtext("{*}Size", "")),
                        _time(entry.findtext("{*}LastModified", "")),
                    )
                )
            if root.findtext("{*}IsTruncated") != "true":
                return found
            following = {
                "versions": "",
                "prefix": prefix,
                "key-marker": root.findtext("{*}NextKeyMarker", ""),
                "version-id-marker": root.findtext("{*}NextVersionIdMarker", ""),
            }
            if following == query:
                raise StorageError(UNREADABLE)
            query = following

    def get(self, version: Version) -> bytes:
        path = f"/{version.bucket}/{version.name}"
        query = {"versionId": version.version_id}
        return self._call("load the file", "GET", path, query)[1]

    def locked_until(self, bucket: str, name: str, version_id: str) -> datetime | None:
        """Until when this version cannot be deleted. None: it is not locked."""
        path = f"/{bucket}/{name}"
        query = {"retention": "", "versionId": version_id}
        try:
            _, text = self._call("tell the lock of the file", "GET", path, query)
        except StorageError as error:
            # No lock on this file, or a bucket without Object Lock.
            if "NoSuchObjectLockConfiguration" in str(error) or "InvalidRequest" in str(
                error
            ):
                return None
            raise
        until = _xml(text).findtext("{*}RetainUntilDate")
        return _time(until) if until else None


UNREADABLE = "The answer of the storage cannot be read."


def _xml(text: bytes) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(text)
    except (ElementTree.ParseError, ValueError, LookupError):
        raise StorageError(UNREADABLE) from None


def _size(text: str) -> int:
    if not text.isdecimal():
        raise StorageError(UNREADABLE)
    return int(text)


def _time(text: str) -> datetime:
    """A time with its time zone, as S3 writes it."""
    try:
        time_of_it = datetime.fromisoformat(text)
    except ValueError:
        raise StorageError(UNREADABLE) from None
    if time_of_it.tzinfo is None:
        raise StorageError(UNREADABLE)
    return time_of_it


def _code(error: urllib.error.HTTPError) -> str:
    """The error code of S3, such as AccessDenied. The rest is not shown."""
    try:
        return ElementTree.fromstring(error.read()).findtext("{*}Code", "")
    except (ElementTree.ParseError, OSError, http.client.HTTPException):
        return ""
