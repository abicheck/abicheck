# SPDX-License-Identifier: Apache-2.0
"""Small L2 pairs with independent ELF witnesses for the diagnostic checklist."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from abiforge.checkers.protocol import Judgement
from abiforge.model.calibration_evidence import PROFILES
from abiforge.run.linux_calibration import _scan, release_sections


@dataclass(frozen=True)
class Provider:
    header: str
    body: str
    flags: tuple[str, ...] = ()
    cxx: bool = False


def _provider(edit: str, changed: bool) -> Provider:
    if edit == "return-state":
        flag = "std" if changed else "cld"
        return Provider(
            "int api(void);",
            f'__asm__(".text\\n.globl api\\n.type api,@function\\napi:\\n'
            f'xor %eax,%eax\\n{flag}\\nret\\n.size api,.-api");',
        )
    if edit in ("x32", "i386"):
        # Real GNU multilib linker emulations, without a foreign libc or CRT.
        flag = "-mx32" if edit == "x32" else "-m32"
        flags = ("-nostdlib", flag) if changed else ("-nostdlib",)
        return Provider("int api(void);", "int api(void){return 1;}", flags)
    if edit == "alias":
        target = "other" if changed else "base"
        return Provider(
            "extern int base,other,mirror;",
            f'int base,other; extern int mirror __attribute__((alias("{target}")));',
        )
    if edit == "slot":
        extra = "virtual int more();" if changed else ""
        body = "int Widget::more(){return 2;}" if changed else ""
        return Provider(
            f"struct Widget {{ {extra} virtual int read(); }};",
            "int Widget::read(){return 1;} " + body,
            cxx=True,
        )
    if edit == "precision":
        real = "__float128" if changed else "long double"
        return Provider(
            f"{real} half({real});", f"{real} half({real} x){{return x/2;}}", cxx=True
        )
    if edit == "asan":
        return Provider(
            "int api(int *);",
            "int api(int *p){return *p;}",
            ("-fsanitize=address",) if changed else (),
        )
    if edit == "unlisted":
        extra = "" if changed else "int unseen(void){return 2;} int storage=3;"
        return Provider("int api(void);", "int api(void){return 1;} " + extra)
    raise ValueError(edit)


def _read(*args: str) -> str:
    return subprocess.check_output(args, text=True, timeout=30)


def _observe(edit: str, so: Path) -> str:
    path = str(so)
    release_sections(_read("readelf", "-SW", path))
    if edit == "return-state":
        probe = so.parent / "probe.S"
        probe.write_text(
            """.text
.globl main
.type main,@function
main:
    sub $8,%rsp
    call api@PLT
    pushfq
    pop %rax
    cld
    shr $10,%eax
    and $1,%eax
    add $8,%rsp
    ret
.section .note.GNU-stack,"",@progbits
""",
            encoding="utf-8",
        )
        exe = so.parent / "probe"
        subprocess.run(
            ["gcc", str(probe), str(so), "-Wl,-rpath,$ORIGIN", "-o", str(exe)],
            check=True,
            timeout=30,
        )
        code = subprocess.run([str(exe)], check=False, timeout=15).returncode
        if code not in (0, 1):
            raise ValueError(f"unexpected machine-state probe exit {code}")
        return "DF set" if code else "DF clear"
    if edit in ("x32", "i386"):
        data = so.read_bytes()[:20]
        if data[:4] != b"\x7fELF" or data[5] != 1:
            raise ValueError("expected little-endian ELF")
        return f"class={data[4]},machine={int.from_bytes(data[18:20], 'little')}"
    if edit == "asan":
        return (
            "libasan"
            if "Shared library: [libasan.so" in _read("readelf", "-dW", path)
            else "absent"
        )
    symbols = {}
    for line in _read("nm", "-D", "-P", "-S", "--defined-only", path).splitlines():
        name, _, *values = line.split()
        symbols[name] = values
    if edit == "slot":
        return str(int(symbols["_ZTV6Widget"][1], 16))
    if edit == "alias":
        if symbols["base"][0] == symbols["other"][0]:
            raise ValueError("alias targets share storage")
        return next(
            k for k in ("base", "other") if symbols[k][0] == symbols["mirror"][0]
        )
    if edit == "precision":
        return " ".join(sorted(k for k in symbols if k.startswith("_Z4half")))
    if edit == "unlisted":
        return " ".join(sorted(symbols.keys() & {"api", "unseen", "storage"}))
    raise ValueError(edit)


# ELFCLASS64=2, ELFCLASS32=1, EM_X86_64=62, EM_386=3. In the Itanium
# example the two prefix words and one slot grow by one pointer.
_EXPECTED = {
    "x32": ("class=2,machine=62", "class=1,machine=62"),
    "i386": ("class=2,machine=62", "class=1,machine=3"),
    "alias": ("base", "other"),
    "slot": ("24", "32"),
    "precision": ("_Z4halfe", "_Z4halfg"),
    "asan": ("absent", "libasan"),
    "unlisted": ("api storage unseen", "api"),
    "return-state": ("DF clear", "DF set"),
}


def replay(
    root: Path, edit: str, backend: str
) -> tuple[Judgement, Judgement, dict[str, str]]:
    facts = {}
    for name in ("old", "new", "control"):
        folder = root / name
        folder.mkdir(parents=True)
        provider = _provider(edit, name == "new")
        body = provider.body
        if name == "control":
            body += "\n__attribute__((used)) static int private_data=42;"
        (folder / "api.h").write_text(provider.header + "\n", encoding="utf-8")
        (folder / "api.c").write_text(
            '#include "api.h"\n' + body + "\n", encoding="utf-8"
        )
        compiler, std = ("g++", "c++17") if provider.cxx else ("gcc", "c17")
        subprocess.run(
            [
                compiler,
                f"-std={std}",
                "-O2",
                "-g0",
                "-s",
                "-shared",
                "-fPIC",
                *provider.flags,
                "api.c",
                "-o",
                "libpilot.so",
            ],
            cwd=folder,
            check=True,
            timeout=30,
        )
        facts[name] = _observe(edit, folder / "libpilot.so")
    old, new = _EXPECTED[edit]
    if facts != {"old": old, "new": new, "control": old}:
        raise ValueError(f"{edit} ELF witness disagrees: {facts}")

    def compare(name: str) -> Judgement:
        return _scan(
            root / "old",
            root / name,
            backend,
            PROFILES["L2"],
            _provider(edit, False).cxx,
        )

    return compare("new"), compare("control"), facts
