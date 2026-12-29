# SPDX-License-Identifier: Apache-2.0
"""Replay frozen multi-TU clients against two real liblzma releases."""

from __future__ import annotations

import re
from pathlib import Path

from abiforge.run.elf_release_upgrade import Probe, VersionedImport, main

CHECKS = """\
#include <lzma.h>
#include <string.h>

static const uint8_t sample[] = "A frozen client exercises multiple liblzma contracts.";

static lzma_ret packed_sample(uint8_t *packed, size_t *length, size_t capacity) {
    return lzma_easy_buffer_encode(1, LZMA_CHECK_CRC64, NULL, sample, sizeof sample,
                                   packed, length, capacity);
}

int xz_stream(void) {
    uint8_t packed[512], restored[128];
    lzma_stream encoder = LZMA_STREAM_INIT, decoder = LZMA_STREAM_INIT;
    if (lzma_easy_encoder(&encoder, 1, LZMA_CHECK_CRC64) != LZMA_OK) return 1;
    encoder.next_in = sample;
    encoder.avail_in = 11;
    encoder.next_out = packed;
    encoder.avail_out = sizeof packed;
    if (lzma_code(&encoder, LZMA_RUN) != LZMA_OK || encoder.avail_in != 0) {
        lzma_end(&encoder);
        return 2;
    }
    encoder.avail_in = sizeof sample - 11;
    lzma_ret result = lzma_code(&encoder, LZMA_FINISH);
    size_t encoded = encoder.total_out;
    lzma_end(&encoder);
    if (result != LZMA_STREAM_END) return 3;

    if (lzma_stream_decoder(&decoder, UINT64_MAX, 0) != LZMA_OK) return 4;
    decoder.next_in = packed;
    decoder.avail_in = encoded;
    decoder.next_out = restored;
    decoder.avail_out = sizeof restored;
    result = lzma_code(&decoder, LZMA_FINISH);
    size_t decoded = decoder.total_out, remaining = decoder.avail_in;
    lzma_end(&decoder);
    return result != LZMA_STREAM_END || remaining || decoded != sizeof sample ||
        memcmp(sample, restored, sizeof sample) != 0;
}

int xz_buffer(void) {
    uint8_t packed[512], restored[128];
    size_t encoded = 0, input = 0, decoded = 0;
    uint64_t limit = UINT64_MAX;
    if (packed_sample(packed, &encoded, sizeof packed) != LZMA_OK) return 1;
    if (lzma_stream_buffer_decode(&limit, 0, NULL, packed, &input, encoded,
                                  restored, &decoded, sizeof restored) != LZMA_OK) return 2;
    return input != encoded || decoded != sizeof sample ||
        memcmp(sample, restored, sizeof sample) != 0;
}

int xz_limits(void) {
    uint8_t packed[512], restored[128];
    size_t encoded = 0, input = 0, decoded = 0;
    uint64_t limit = 1;
    if (packed_sample(packed, &encoded, sizeof packed) != LZMA_OK) return 1;
    if (lzma_stream_buffer_decode(&limit, 0, NULL, packed, &input, encoded,
                                  restored, &decoded, sizeof restored) != LZMA_MEMLIMIT_ERROR)
        return 2;
    limit = UINT64_MAX;
    input = decoded = 0;
    return lzma_stream_buffer_decode(&limit, 0, NULL, packed, &input, encoded,
                                     restored, &decoded, 1) != LZMA_BUF_ERROR;
}

int xz_filter_properties(void) {
    lzma_options_lzma options;
    if (lzma_lzma_preset(&options, 1)) return 1;
    lzma_filter write = {LZMA_FILTER_LZMA2, &options};
    uint8_t properties[5], copy[5];
    uint32_t count = 0;
    if (lzma_properties_size(&count, &write) != LZMA_OK || count != 1) return 2;
    if (lzma_properties_encode(&write, properties) != LZMA_OK) return 3;

    lzma_filter read[] = {{LZMA_FILTER_LZMA2, NULL}, {LZMA_VLI_UNKNOWN, NULL}};
    if (lzma_properties_decode(read, NULL, properties, count) != LZMA_OK) return 4;
    lzma_ret result = lzma_properties_encode(read, copy);
    lzma_filters_free(read, NULL);
    return result != LZMA_OK || memcmp(properties, copy, count) != 0;
}

int xz_checksums(void) {
    static const uint8_t bytes[] = "123456789";
    uint32_t crc32 = lzma_crc32(bytes, 9, 0);
    uint64_t crc64 = lzma_crc64(bytes, 9, 0);
    return crc32 != UINT32_C(0xcbf43926) || crc64 != UINT64_C(0x995dc9bbdf1939fa) ||
        lzma_crc32(bytes + 4, 5, lzma_crc32(bytes, 4, 0)) != crc32 ||
        lzma_crc64(bytes + 4, 5, lzma_crc64(bytes, 4, 0)) != crc64;
}
"""


def _version(header: Path) -> str:
    declarations = (header.parent / "lzma/version.h").read_text(encoding="utf-8")
    version = dict(
        re.findall(
            r"^#\s*define\s+LZMA_VERSION_(MAJOR|MINOR|PATCH)\s+(\d+)",
            declarations,
            re.M,
        )
    )
    return ".".join(version[key] for key in ("MAJOR", "MINOR", "PATCH"))


def _headers(header: Path) -> tuple[Path, ...]:
    return (header, *sorted((header.parent / "lzma").glob("*.h")))


BLOCK_SIZE = """\
#include <lzma.h>
int main(void) {
    lzma_options_lzma options;
    if (lzma_lzma_preset(&options, 1)) return 1;
    lzma_filter filters[] = {{LZMA_FILTER_LZMA2, &options}, {LZMA_VLI_UNKNOWN, NULL}};
    uint64_t size = lzma_mt_block_size(filters);
    return size == 0 || size == UINT64_MAX;
}
"""


PROBE = Probe(
    soname="liblzma.so.5",
    header="lzma.h",
    header_version=_version,
    input_headers=_headers,
    runtime_version="lzma_version_string()",
    source=CHECKS,
    checks=(
        "xz_stream",
        "xz_buffer",
        "xz_limits",
        "xz_filter_properties",
        "xz_checksums",
    ),
    imports=(
        "lzma_easy_buffer_encode",
        "lzma_easy_encoder",
        "lzma_code",
        "lzma_end",
        "lzma_stream_decoder",
        "lzma_stream_buffer_decode",
        "lzma_lzma_preset",
        "lzma_properties_size",
        "lzma_properties_encode",
        "lzma_properties_decode",
        "lzma_filters_free",
        "lzma_crc32",
        "lzma_crc64",
        "lzma_version_string",
    ),
    versioned_import=VersionedImport("lzma_mt_block_size", "XZ_5.6.0", BLOCK_SIZE),
)


if __name__ == "__main__":
    main(PROBE)
