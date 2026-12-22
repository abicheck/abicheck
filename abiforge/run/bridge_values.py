# SPDX-License-Identifier: Apache-2.0
"""Differential value probes for the proposed Rattle bridge boundary."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

# The C side accepts arbitrary byte slices, including NUL and malformed UTF-8.
_C = r"""
#include <stdio.h>
#include <stddef.h>
static int space(unsigned char c) {
    return c == 9 || c == 10 || c == 12 || c == 13 || c == 32;
}
int main(void) {
    unsigned char buf[4096];
    size_t n;
    while (scanf("%zu", &n) == 1) {
        if (n > sizeof buf || getchar() != ':' || fread(buf,1,n,stdin) != n) return 2;
        size_t a=0, b=n;
        while (a<b && space(buf[a])) ++a;
        while (b>a && space(buf[b-1])) --b;
        printf("%zu %zu\n",a,b);
    }
    return ferror(stdin) || !feof(stdin);
}
"""
_NODE = r"""
const crypto = require('node:crypto');
const decoder = new TextDecoder('utf-8',{fatal:true,ignoreBOM:true});
const rows = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
const ws = new Set([32,9,10,12,13]);
const outputs = rows.map(({id,hex}) => {
    const buf = Buffer.from(hex,'hex');
    let lo=0, hi=buf.length;
    while (lo < hi && ws.has(buf[lo])) lo++;
    while (hi > lo && ws.has(buf[hi-1])) hi--;
    let text = null;
    try { text = decoder.decode(buf); }
    catch (err) { if (err.code !== 'ERR_ENCODING_INVALID_ENCODED_DATA') throw err; }
    const value = text === null ? null : text.replace(/^[\t\n\f\r ]+|[\t\n\f\r ]+$/g,'');
    return {id, trim:buf.subarray(lo,hi).toString('hex'),
            utf16:value === null ? null : Buffer.from(value,'utf16le').toString('hex'),
            sha256:Array.from(crypto.createHash('sha256').update(buf).digest())};
});
process.stdout.write(JSON.stringify(outputs));
"""


def vectors() -> list[dict[str, Any]]:
    """All single byte edges plus structured strings and binary inputs."""
    data = [
        b"",
        b"abc",
        b" \t\n\f\r",
        b"a\x00b",
        bytes(range(256)),
        b"\xc0\x80",
        b"\xed\xa0\x80",
        b"\xf0\x9f",
        b"\xf4\x90\x80\x80",
    ]
    data.extend(bytes([n]) for n in range(256))
    data.extend(
        b"\t" + s.encode() + b"\r\n"
        for s in (
            "é",
            "e\u0301",
            "🌍",
            "\ufeffabc",
            "\u00a0x\u00a0",
            "\u2003",
            "\x0bx\x0b",
            "a\x00🌍",
        )
    )
    return [dict(id=i, hex=b.hex()) for i, b in enumerate(data)]


def reference(rows: list[dict[str, Any]], out: Path, cc: str) -> list[dict[str, Any]]:
    source = out / "trim.c"
    source.write_text(_C)
    exe = out / "trim"
    subprocess.run([cc, "-std=c11", "-O2", source, "-o", exe], check=True, timeout=60)
    values = [bytes.fromhex(r["hex"]) for r in rows]
    payload = b"".join(str(len(v)).encode() + b":" + v for v in values)
    bounds = subprocess.check_output([exe], input=payload, timeout=15).splitlines()
    expected = []
    for row, raw, pair in zip(rows, values, bounds, strict=True):
        lo, hi = map(int, pair.split())
        trimmed = raw[lo:hi]
        if not 0 <= lo <= hi <= len(raw) or trimmed != raw.strip(b"\t\n\f\r "):
            raise ValueError(f"C slice disagreement at {row['id']}")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            units = None
        else:
            units = text.strip("\t\n\f\r ").encode("utf-16-le").hex()
        expected.append(
            dict(
                id=row["id"],
                trim=trimmed.hex(),
                utf16=units,
                sha256=list(hashlib.sha256(raw).digest()),
            )
        )
    return expected


def compare(expected: list[dict[str, Any]], observed: Any) -> list[dict[str, Any]]:
    """Require exactly one response per input, independently of output order."""
    if not isinstance(observed, list) or len(observed) != len(expected):
        raise ValueError("incomplete response inventory")
    by_id = {r["id"]: r for r in expected}
    errors = []
    for row in observed:
        if (
            not isinstance(row, dict)
            or type(row.get("id")) is not int
            or row["id"] not in by_id
        ):
            raise ValueError("invalid, duplicate or unknown response id")
        want = by_id.pop(row["id"])
        if row.keys() != want.keys():
            raise ValueError(f"unexpected fields at {row['id']}")
        for field in ("trim", "utf16", "sha256"):
            got = row[field]
            reason = "value"
            if field == "sha256":
                if not isinstance(got, list) or len(got) != 32:
                    reason = "width"
                elif any(type(v) is not int or not 0 <= v <= 255 for v in got):
                    reason = "byte"
            if reason != "value" or got != want[field]:
                errors.append(
                    dict(
                        id=row["id"],
                        field=field,
                        reason=reason,
                        expected=want[field],
                        observed=got,
                    )
                )
    return errors


def run(out: Path, cc: str = "gcc", candidate: Path | None = None) -> dict[str, Any]:
    out = out.resolve()
    out.mkdir(parents=True)
    rows = vectors()
    payload = json.dumps(rows, indent=2)
    (out / "inputs.json").write_text(payload)
    expected = reference(rows, out, cc)
    (out / "expected.json").write_text(json.dumps(expected))
    script = out / "probe.cjs"
    script.write_text(_NODE)
    outputs = {
        "node": subprocess.check_output(
            ["node", script], input=payload, text=True, timeout=30
        )
    }
    if candidate is not None:
        outputs["candidate"] = candidate.read_text(encoding="utf-8")
    errors = {}
    for lane, raw in outputs.items():
        (out / f"{lane}.json").write_text(raw, encoding="utf-8")
        errors[lane] = compare(expected, json.loads(raw))
    summary = dict(schema=1, cases=len(rows), errors=errors)
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--cc", choices=["gcc", "clang"], default="gcc")
    parser.add_argument("--candidate", type=Path)
    args = parser.parse_args()
    report = run(args.out, args.cc, args.candidate)
    raise SystemExit(int(any(report["errors"].values())))
