# SPDX-License-Identifier: Apache-2.0
"""Replay frozen multi-TU clients against two real zlib releases."""

from __future__ import annotations

import re
from pathlib import Path

from abiforge.run.elf_release_upgrade import Probe, main

CHECKS = """\
#include <stdio.h>
#include <string.h>
#include <zlib.h>

static unsigned char sample[] = "A frozen client exercises multiple zlib contracts.";

int zlib_stream(void) {
    unsigned char packed[128], restored[128];
    z_stream encoder = {0}, decoder = {0};
    if (deflateInit(&encoder, Z_DEFAULT_COMPRESSION) != Z_OK) return 1;
    encoder.next_in = sample;
    encoder.avail_in = 9;
    encoder.next_out = packed;
    encoder.avail_out = sizeof packed;
    int first = deflate(&encoder, Z_SYNC_FLUSH);
    if (first != Z_OK || encoder.avail_in != 0) {
        deflateEnd(&encoder);
        return 2;
    }
    encoder.avail_in = sizeof sample - 9;
    int result = deflate(&encoder, Z_FINISH);
    uLong encoded = encoder.total_out;
    if (deflateEnd(&encoder) != Z_OK || result != Z_STREAM_END) return 3;

    if (inflateInit(&decoder) != Z_OK) return 4;
    decoder.next_in = packed;
    decoder.avail_in = (uInt)encoded;
    decoder.next_out = restored;
    decoder.avail_out = sizeof restored;
    result = inflate(&decoder, Z_FINISH);
    uLong decoded = decoder.total_out;
    if (inflateEnd(&decoder) != Z_OK || result != Z_STREAM_END) return 5;
    return decoded != sizeof sample || memcmp(sample, restored, sizeof sample) != 0;
}

int zlib_stream_size(void) {
    z_stream encoder = {0}, decoder = {0};
    if (deflateInit_(&encoder, Z_DEFAULT_COMPRESSION, ZLIB_VERSION,
                     sizeof(z_stream) - 1) != Z_VERSION_ERROR) return 1;
    return inflateInit_(&decoder, ZLIB_VERSION, sizeof(z_stream) - 1) != Z_VERSION_ERROR;
}

int zlib_buffer(void) {
    unsigned char packed[128], restored[128];
    uLongf encoded = sizeof packed, decoded = sizeof restored;
    if (compressBound(sizeof sample) > sizeof packed) return 1;
    if (compress2(packed, &encoded, sample, sizeof sample, Z_BEST_COMPRESSION) != Z_OK)
        return 2;
    uLong source = encoded;
    if (uncompress2(restored, &decoded, packed, &source) != Z_OK) return 3;
    if (decoded != sizeof sample || source != encoded ||
        memcmp(sample, restored, sizeof sample) != 0) return 4;
    decoded = 1;
    return uncompress(restored, &decoded, packed, encoded) != Z_BUF_ERROR;
}

int zlib_gzip(void) {
    static const char name[] = "probe.gz";
    unsigned char restored[128];
    gzFile file = gzopen(name, "wb");
    if (!file) return 1;
    int written = gzwrite(file, sample, sizeof sample);
    int flushed = gzflush(file, Z_SYNC_FLUSH);
    int closed = gzclose(file);
    if (written != sizeof sample || flushed != Z_OK || closed != Z_OK) return 2;

    file = gzopen(name, "rb");
    if (!file) return 3;
    int first = gzread(file, restored, 9);
    z_off_t position = gztell(file);
    z_off_t seek = gzseek(file, 9, SEEK_SET);
    int rest = gzread(file, restored + 9, sizeof restored - 9);
    int eof = gzeof(file);
    closed = gzclose(file);
    if (remove(name) != 0) return 4;
    return first != 9 || position != 9 || seek != 9 || rest != sizeof sample - 9 ||
        !eof || closed != Z_OK || memcmp(sample, restored, sizeof sample) != 0;
}

int zlib_checksums(void) {
    static const unsigned char bytes[] = "123456789";
    uLong crc = crc32(0, bytes, 9);
    uLong adler = adler32(1, bytes, 9);
    uLong combined_crc = crc32_combine(crc32(0, bytes, 4), crc32(0, bytes + 4, 5), 5);
    uLong combined_adler = adler32_combine(adler32(1, bytes, 4), adler32(1, bytes + 4, 5), 5);
    return crc != 0xcbf43926UL || adler != 0x091e01deUL ||
        combined_crc != crc || combined_adler != adler;
}
"""


def _version(header: Path) -> str:
    (version,) = re.findall(
        r'^#\s*define\s+ZLIB_VERSION\s+"([^"]+)"',
        header.read_text(encoding="utf-8"),
        re.M,
    )
    return version


PROBE = Probe(
    soname="libz.so.1",
    header="zlib.h",
    header_version=_version,
    input_headers=lambda header: (header, header.with_name("zconf.h")),
    runtime_version="zlibVersion()",
    source=CHECKS,
    checks=(
        "zlib_stream",
        "zlib_stream_size",
        "zlib_buffer",
        "zlib_gzip",
        "zlib_checksums",
    ),
    imports=(
        "deflateInit_",
        "deflate",
        "deflateEnd",
        "inflateInit_",
        "inflate",
        "inflateEnd",
        "compressBound",
        "compress2",
        "uncompress2",
        "uncompress",
        "gzopen",
        "gzwrite",
        "gzflush",
        "gzread",
        "gztell",
        "gzseek",
        "gzeof",
        "gzclose",
        "crc32",
        "adler32",
        "crc32_combine",
        "adler32_combine",
        "zlibVersion",
    ),
)


if __name__ == "__main__":
    main(PROBE)
