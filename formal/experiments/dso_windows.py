# SPDX-License-Identifier: Apache-2.0
"""Observe all five four-byte reads of the frozen client's eight-byte record.

python -m formal.experiments.dso_windows --out /workspace/Scope-Proof/windows

The offsets 1, 2 and 3 use a byte copy, avoiding a misaligned unsigned
lvalue. The same construction at 0 and 4 gives the original two controls.
Linux exposes only the low eight exit bits. A second caller links the
same reader object directly and prints the full unsigned result. Check
that its linked read_tag bytes equal the code packed in the shared object.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from formal.experiments import dso_replacement as dso
from formal.experiments.projection_replay import read_code

READER = """unsigned read_tag(const struct R *p) {
    unsigned value;
    __builtin_memcpy(&value, (const unsigned char *)p + OFFSET, sizeof value);
    return value;
}"""

HARNESS = r"""
#include <stdio.h>
#include <string.h>

struct R { FIELDS };
#ifdef __cplusplus
extern "C"
#endif
unsigned read_tag(const struct R *);

int main(void) {
    const struct R input = {7u, 11u};
    const unsigned char bytes[8] = {7, 0, 0, 0, 11, 0, 0, 0};
    if (sizeof(unsigned) != 4 || sizeof input != sizeof bytes ||
        memcmp(&input, bytes, sizeof input)) return 2;
    printf("%u\n", read_tag(&input));
    return 0;
}
"""


def campaign(root: Path, compiler: str, std: str) -> dict[str, object]:
    files = dso.collect(root, compiler, std)
    lean = Path(dso.__file__).parents[1] / "lean/AbiLean/DsoImages.lean"
    if dso.export(files) != lean.read_text(encoding="utf-8"):
        raise ValueError("baseline differs from the Lean images")
    record = files["client"][dso.RECORD : dso.RECORD + 8]
    client = root / "client"
    ext = ".c" if std == "c17" else ".cpp"
    flags = [compiler, f"-std={std}", "-O2", "-fcf-protection=none"]
    source = root / f"observe{ext}"
    source.write_text(HARNESS.replace("FIELDS", dso.OLD), encoding="ascii")
    harness = source.with_suffix(".o")
    subprocess.run([*flags, "-c", source, "-o", harness], check=True)

    rows = []
    for off in range(5):
        directory = root / f"offset-{off}"
        directory.mkdir(exist_ok=True)
        code = dso.section(
            directory / f"reader{ext}",
            flags,
            dso.OLD,
            READER.replace("OFFSET", str(off)),
            ".text",
        )
        image = dso.provider(code, "changed")
        # Compare the complete generated file including headers and tables.
        reference = bytearray(files["changed"] if off else files["old"])
        if off:
            reference[234] = off
        if image != reference:
            raise ValueError(
                f"{compiler} emitted unexpected code at {off}: {code.hex()}"
            )
        library = directory / dso.SONAME
        library.write_bytes(image)

        expected = int.from_bytes(record[off : off + 4], "little")
        status = dso.run_client(client, directory, expected % 256)
        log = directory / "loader.log"
        binding = f"binding file {client} [0] to {library} [0]: normal symbol `read_tag' [TAG_1.0]"
        if not any(
            line.endswith(binding)
            for line in log.read_text(encoding="utf-8").splitlines()
        ):
            raise ValueError(f"unexpected binding in {log}")

        # Relink the independent observer with the exact object whose
        # .text supplied this DSO. Keep the frozen ELF client untouched.
        observe = directory / "observe"
        subprocess.run(
            [compiler, harness, directory / "reader.o", "-o", observe], check=True
        )
        if bytes(read_code(observe)) != code:
            raise ValueError("linker changed the observer's reader bytes")
        output = subprocess.check_output(
            [observe], text=True, timeout=5, env={"LC_ALL": "C"}
        )
        (directory / "observed.txt").write_text(output, encoding="ascii")
        value = int(output)
        if value != expected or status != value % 256:
            raise ValueError(
                f"offset {off}: returned {value}, exit {status}, expected {expected}"
            )
        if client.read_bytes() != files["client"] or library.read_bytes() != image:
            raise ValueError("file changed between calls")
        rows.append(
            {
                "offset": off,
                "code": code.hex(),
                "file": str(library.relative_to(root)),
                "sha256": hashlib.sha256(image).hexdigest(),
                "expected_u32": expected,
                "observed_u32": value,
                "observer": str(observe.relative_to(root)),
                "expected_exit": expected % 256,
                "observed_exit": status,
                "trace": str(log.relative_to(root)),
            }
        )

    result = {
        "build": "receipt.json",
        "client_sha256": hashlib.sha256(files["client"]).hexdigest(),
        "record": list(record),
        "windows": rows,
    }
    (root / "windows.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    root = parser.parse_args().out.resolve()
    c = campaign(root / "c17", "gcc", "c17")
    cpp = campaign(root / "c++17", "g++", "c++17")
    if c != cpp:
        raise ValueError("C and C++ results or file hashes differ")
    print("All five offsets agree in C17 and C++17")


if __name__ == "__main__":
    main()
