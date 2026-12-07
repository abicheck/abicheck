# SPDX-License-Identifier: Apache-2.0
"""Decode one bounded DPC++ device image payload."""

from __future__ import annotations

import zstandard

ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
MAX_IMAGE_BYTES = 64 << 20


def decompress_sycl_payload(frame: bytes) -> bytes | None:
    try:
        params = zstandard.get_frame_parameters(frame)
        if params.window_size > MAX_IMAGE_BYTES:
            return None
        if (
            params.content_size != zstandard.CONTENTSIZE_UNKNOWN
            and params.content_size > MAX_IMAGE_BYTES
        ):
            return None
        return zstandard.ZstdDecompressor().decompress(
            frame, max_output_size=MAX_IMAGE_BYTES, allow_extra_data=False
        )
    except zstandard.ZstdError:
        return None
