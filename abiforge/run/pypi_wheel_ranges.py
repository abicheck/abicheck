# SPDX-License-Identifier: Apache-2.0
"""Seekable PyPI wheel access for ZIP inventories without downloading libraries."""

from __future__ import annotations

import io
import re
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

_BLOCK = 131072
_MAX_RANGE_BYTES = 64 * 1024 * 1024
_CONTENT_RANGE = re.compile(r"bytes (\d+)-(\d+)/(\d+)")


def validate_wheel_origin(url: str) -> None:
    origin = urlsplit(url)
    if origin.scheme != "https" or origin.netloc != "files.pythonhosted.org":
        raise ValueError(f"wheel URL must use https://files.pythonhosted.org: {url!r}")


class _WheelRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        validate_wheel_origin(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class RemoteWheel(io.RawIOBase):
    """Read one stable wheel entity. Each ZIP seek uses the cached range first."""

    def __init__(self, url: str, *, timeout: float = 30) -> None:
        super().__init__()
        validate_wheel_origin(url)
        self._url = url
        self._timeout = timeout
        self._opener = build_opener(_WheelRedirects)
        self._position = 0
        self._etag: str | None = None
        try:
            self._start, self._size, self._buffer = self._fetch(f"bytes=-{_BLOCK}")
        except HTTPError as exc:
            if exc.code != 416:
                raise
            self._start, self._size, self._buffer = self._fetch(f"bytes=0-{_BLOCK - 1}")

    def _fetch(self, byte_range: str) -> tuple[int, int, bytes]:
        headers = {"Range": byte_range, "Accept-Encoding": "identity"}
        if self._etag is not None:
            headers["If-Match"] = self._etag
        request = Request(self._url, headers=headers)
        with self._opener.open(request, timeout=self._timeout) as response:
            match = _CONTENT_RANGE.fullmatch(response.headers.get("Content-Range", ""))
            if response.status != 206 or match is None:
                raise OSError("PyPI did not return the requested byte range")
            start, end, total = map(int, match.groups())
            length = end - start + 1
            requested_start, _, requested_end = byte_range.removeprefix(
                "bytes="
            ).partition("-")
            expected_start, expected_end = (
                (int(requested_start), min(int(requested_end), total - 1))
                if requested_start
                else (max(0, total - int(requested_end)), total - 1)
            )
            if length <= 0 or (start, end) != (expected_start, expected_end):
                raise OSError("PyPI returned an unexpected byte range")
            if length > _MAX_RANGE_BYTES:
                raise OSError("wheel ZIP index exceeds the range read limit")
            etag = response.headers.get("ETag")
            if self._etag is not None and etag != self._etag:
                raise OSError("wheel identity changed between range reads")
            self._etag = etag
            payload = response.read(length + 1)
            if len(payload) != length:
                raise OSError("wheel range length differs from Content-Range")
            return start, total, payload

    def seekable(self) -> bool:
        return not self.closed

    def readable(self) -> bool:
        return not self.closed

    def tell(self) -> int:
        return self._position

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._position, io.SEEK_END: self._size}
        if whence not in base or base[whence] + offset < 0:
            raise OSError("invalid wheel seek")
        self._position = base[whence] + offset
        return self._position

    def read(self, size: int = -1) -> bytes:
        if self.closed:
            raise ValueError("I/O operation on closed wheel")
        start = self._position
        stop = self._size if size < 0 else min(self._size, start + size)
        if start >= stop:
            return b""
        offset = start - self._start
        if offset < 0 or stop - self._start > len(self._buffer):
            end = min(max(stop, start + _BLOCK), self._size) - 1
            fetched, total, payload = self._fetch(f"bytes={start}-{end}")
            if fetched != start or total != self._size:
                raise OSError("wheel size changed between range reads")
            self._start, self._buffer = fetched, payload
            offset = 0
        self._position = stop
        return self._buffer[offset : offset + stop - start]
