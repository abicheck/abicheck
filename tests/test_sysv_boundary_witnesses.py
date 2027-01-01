# SPDX-License-Identifier: Apache-2.0
"""Native controls for operation classes missing from the 186-row corpus."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from shutil import which
from subprocess import CompletedProcess, run

import pytest

from abiforge.model.sysv_contextual_scenarios import Reachability, existential_verdict
from abiforge.run.c_abi_l2 import native_glibc_version
from tests._abicheck_subprocess import abicheck_command
from tests._joint_return import assembly as _assembly

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not native_glibc_version() or not which("gcc"),
        reason="requires GCC and the glibc x86-64 SysV loader",
    ),
]


def _build(path: Path, source: str, *flags: str, suffix: str = ".c") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    unit = path.with_name(path.name + suffix)
    unit.write_text(source, encoding="utf-8")
    compiler = "g++" if suffix == ".cpp" else "gcc"
    run([compiler, str(unit), *flags, "-o", str(path)], check=True, timeout=30)
    return path


def _dso(
    root: Path, source: str, *flags: str, suffix: str = ".c", name: str = "libpilot.so"
) -> Path:
    return _build(
        root / name,
        source,
        "-shared",
        "-fPIC",
        f"-Wl,-soname,{name}",
        *flags,
        suffix=suffix,
    )


def _probe(root: Path, old: Path, source: str) -> Path:
    return _build(
        root / "probe", source, "-L", str(old.parent), "-lpilot", "-Wl,-z,now"
    )


def _run(probe: Path, provider: Path, *extra_paths: Path) -> CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in {"LD_PRELOAD", "LD_AUDIT"}}
    env["LD_LIBRARY_PATH"] = ":".join(map(str, (provider.parent, *extra_paths)))
    env["LC_ALL"] = "C"
    return run(
        [probe], env=env, text=True, capture_output=True, timeout=15, check=False
    )


def _compare(root: Path, old: Path, new: Path, *flags: str) -> dict:
    result = run(
        abicheck_command("compare", old, new, "-o", "json=-", *flags),
        cwd=root,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.stdout, result.stderr
    return json.loads(result.stdout)


def _native_reachability(probe: Path, old: Path, new: Path) -> str:
    old_status = _run(probe, old).returncode
    new_status = _run(probe, new).returncode
    return existential_verdict(
        [Reachability(probe.name, "native_control", 0, old_status, new_status)]
    )


def _with_dwarf(root: Path, library: Path, suffix: str) -> Path:
    source = library.with_name(library.name + suffix).read_text(encoding="utf-8")
    return _dso(
        root / "debug" / library.parent.name,
        source,
        "-I",
        str(library.parent),
        "-g",
        "-fno-eliminate-unused-debug-types",
        suffix=suffix,
    )


def test_required_export_disappears(tmp_path: Path) -> None:
    old = _dso(tmp_path / "old", "int entry(void) { return 7; }")
    control = _dso(
        tmp_path / "control", "int entry(void) { volatile int n = 7; return n; }"
    )
    new = _dso(tmp_path / "new", "int other(void) { return 7; }")
    probe = _probe(
        tmp_path, old, "int entry(void); int main(void) { return entry() != 7; }"
    )
    assert _run(probe, old).returncode == _run(probe, control).returncode == 0
    broken = _run(probe, new)
    assert broken.returncode and "undefined symbol: entry" in broken.stderr
    assert _compare(tmp_path, old, new, "--depth", "binary")["verdict"] == "BREAKING"
    assert not _compare(tmp_path, old, control, "--depth", "binary")["changes"]


def test_dependency_admission_needs_the_deployed_closure(tmp_path: Path) -> None:
    old = _dso(tmp_path / "old", "int entry(void) { return 7; }")
    extra = _dso(
        tmp_path / "extra",
        "int dependency(void) { return 7; }",
        name="libboundary_dep.so",
    )
    new = _dso(
        tmp_path / "new",
        "int dependency(void); int entry(void) { return dependency(); }",
        "-L",
        str(extra.parent),
        "-lboundary_dep",
    )
    probe = _probe(
        tmp_path, old, "int entry(void); int main(void) { return entry() != 7; }"
    )
    broken = _run(probe, new)
    assert broken.returncode and "libboundary_dep.so" in broken.stderr
    assert _run(probe, old).returncode == _run(probe, new, extra.parent).returncode == 0
    report = _compare(tmp_path, old, new, "--depth", "binary")
    assert any(change["kind"] == "needed_added" for change in report["changes"])
    assert report["verdict"] != "BREAKING"
    command = [
        sys.executable,
        "-m",
        "abiforge.run.sysv_contextual_checks",
        "--auto",
        "--component",
        "public",
        str(old),
        str(new),
        "--probe-load",
        "public",
    ]

    def loader_report(*extra_args: str) -> dict:
        comparison = run(
            [*command, *extra_args],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return json.loads(comparison.stdout)

    existential = loader_report()
    assert existential["existential_verdict"] == "BREAKING"
    assert (
        existential["breaking_routes"][0]["new"] == "load rejected: libboundary_dep.so"
    )
    assert (
        loader_report("--component", "extra", str(extra), str(extra))[
            "existential_verdict"
        ]
        == "UNKNOWN"
    )
    static = run(
        [*command[:-2], "--static-load", "public"],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    proof = json.loads(static.stdout)
    assert proof["existential_verdict"] == "BREAKING"
    assert proof["breaking_routes"][0]["evidence"] == "paired_artifacts"


def test_exported_object_alias_splits(tmp_path: Path) -> None:
    old = _dso(
        tmp_path / "old",
        'int counter; extern int mirror __attribute__((alias("counter")));',
    )
    control = _dso(
        tmp_path / "control",
        'int filler; int counter; extern int mirror __attribute__((alias("counter")));',
    )
    new = _dso(tmp_path / "new", "int counter, mirror;")
    probe = _build(
        tmp_path / "probe",
        r"""
#include <dlfcn.h>
int main(void) {
    void *handle = dlopen("libpilot.so", RTLD_NOW | RTLD_LOCAL);
    if (!handle) return 2;
    int *counter = dlsym(handle, "counter"), *mirror = dlsym(handle, "mirror");
    if (!counter || !mirror) return 3;
    *counter = 7;
    return *mirror != 7;
}
""",
        "-ldl",
    )
    assert _run(probe, old).returncode == _run(probe, control).returncode == 0
    assert _run(probe, new).returncode == 1
    assert any(
        change["kind"] == "exported_object_alias_changed"
        for change in _compare(tmp_path, old, new, "--depth", "binary")["changes"]
    )
    assert not any(
        change["kind"] == "exported_object_alias_changed"
        for change in _compare(tmp_path, old, control, "--depth", "binary")["changes"]
    )


@pytest.mark.parametrize("suffix", [".c", ".cpp"])
def test_compiled_enum_value(tmp_path: Path, suffix: str) -> None:
    if suffix == ".cpp" and not which("g++"):
        pytest.skip("needs G++ for the C++ control")
    declarations = """
#ifdef __cplusplus
extern "C" {
#endif
enum token { valid = VALUE, finish = 9 };
int accepts(enum token);
#ifdef __cplusplus
}
#endif
"""
    libraries = {}
    for name, value, expression in (
        ("old", 1, "t == valid"),
        ("control", 1, "t != valid ? 0 : 1"),
        ("new", 2, "t == valid"),
    ):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "api.h").write_text(
            declarations.replace("VALUE", str(value)), encoding="utf-8"
        )
        libraries[name] = _dso(
            directory,
            f'#include "api.h"\nint accepts(enum token t) {{ return {expression}; }}',
            suffix=suffix,
        )
    old, control, new = (libraries[name] for name in ("old", "control", "new"))
    probe = _build(
        tmp_path / "probe",
        '#include "api.h"\nint main() { return !accepts(valid); }',
        "-I",
        str(old.parent),
        "-L",
        str(old.parent),
        "-lpilot",
        suffix=suffix,
    )
    assert _run(probe, old).returncode == _run(probe, control).returncode == 0
    assert _run(probe, new).returncode == 1
    assert _native_reachability(probe, old, new) == "BREAKING"
    assert _native_reachability(probe, old, control) == "UNKNOWN"
    kind = "enum_member_value_changed"
    assert not any(
        change["kind"] == kind
        for change in _compare(tmp_path, old, new, "--depth", "binary")["changes"]
    )
    debug_old = _with_dwarf(tmp_path, old, suffix)
    for replacement, changed in ((new, True), (control, False)):
        debug_replacement = _with_dwarf(tmp_path, replacement, suffix)
        dwarf_report = _compare(
            tmp_path, debug_old, debug_replacement, "--depth", "binary"
        )
        assert (
            any(change["kind"] == kind for change in dwarf_report["changes"]) == changed
        )
        report = _compare(
            tmp_path,
            old,
            replacement,
            "--depth",
            "headers",
            "--header",
            f"old={old.parent / 'api.h'}",
            "--header",
            f"new={replacement.parent / 'api.h'}",
            "--set",
            f"compile.lang={'c++' if suffix == '.cpp' else 'c'}",
        )
        assert any(change["kind"] == kind for change in report["changes"]) == changed


_STATE_CASES = {
    "callee-saved-rbx": (
        "xor %ebx, %ebx",
        """
        push %rbx
        mov $71, %ebx
        call entry@PLT
        cmp $71, %ebx
        setne %al
        pop %rbx""",
    ),
    "stack-restoration": (
        "ret $8",
        """
        push %r12
        mov %rsp, %r12
        sub $16, %rsp
        call entry@PLT
        lea -16(%r12), %rax
        cmp %rax, %rsp
        setne %al
        mov %r12, %rsp
        pop %r12""",
    ),
    "mxcsr-control-state": (
        "sub $8, %rsp; stmxcsr (%rsp); xorw $0x2000, (%rsp); ldmxcsr (%rsp); add $8, %rsp",
        """
        sub $8, %rsp
        stmxcsr (%rsp)
        call entry@PLT
        stmxcsr 4(%rsp)
        mov (%rsp), %eax
        xor 4(%rsp), %eax
        test $0xffc0, %eax
        setne %al
        ldmxcsr (%rsp)
        add $8, %rsp""",
    ),
    "x87-control-state": (
        "sub $8, %rsp; fnstcw (%rsp); xorw $0x400, (%rsp); fldcw (%rsp); add $8, %rsp",
        """
        sub $8, %rsp
        fnstcw (%rsp)
        call entry@PLT
        fnstcw 2(%rsp)
        mov (%rsp), %ax
        cmp 2(%rsp), %ax
        setne %al
        fldcw (%rsp)
        add $8, %rsp""",
    ),
    "direction-flag-on-return": (
        "std",
        """
        sub $8, %rsp
        call entry@PLT
        pushfq
        pop %rax
        cld
        test $1024, %eax
        setne %al
        add $8, %rsp""",
    ),
}

_STATE_NAMES = {
    "callee-saved-rbx": "RBX",
    "stack-restoration": "RSP",
    "mxcsr-control-state": "MXCSR control bits",
    "x87-control-state": "x87 control word",
    "direction-flag-on-return": "direction flag (DF)",
}

_RESTORATIONS = {
    "callee-saved-rbx": "push %rbx; xor %ebx, %ebx; pop %rbx",
    "stack-restoration": "sub $16, %rsp; add $16, %rsp",
    "mxcsr-control-state": "sub $8, %rsp; stmxcsr (%rsp); stmxcsr 4(%rsp); xorw $0x2000, (%rsp); ldmxcsr (%rsp); ldmxcsr 4(%rsp); add $8, %rsp",
    "x87-control-state": "sub $8, %rsp; fnstcw (%rsp); fnstcw 2(%rsp); xorw $0x400, (%rsp); fldcw (%rsp); fldcw 2(%rsp); add $8, %rsp",
    "direction-flag-on-return": "std; cld",
}


@pytest.mark.parametrize("case", _STATE_CASES)
def test_sysv_machine_state_on_return(tmp_path: Path, case: str) -> None:
    mutation, observation = _STATE_CASES[case]
    # Identical exported sizes avoid using symbol extent as a proxy for state.
    bodies = ("ret", f"{_RESTORATIONS[case]}; ret", f"{mutation}; ret")
    libraries = [
        _dso(
            tmp_path / name,
            _assembly("entry", f"{body}\n.space 40-(.-entry),0x90"),
            "-s",
            suffix=".S",
        )
        for name, body in zip(("old", "control", "new"), bodies, strict=True)
    ]
    old, control, new = libraries
    probe = _build(
        tmp_path / "probe",
        _assembly("main", f"{observation}\nmovzbl %al,%eax\nret"),
        "-L",
        str(old.parent),
        "-lpilot",
        "-Wl,-z,now",
        suffix=".S",
    )
    assert _run(probe, old).returncode == _run(probe, control).returncode == 0
    assert _run(probe, new).returncode == 1
    report = _compare(tmp_path, old, new, "--depth", "binary")
    assert report["verdict"] == "BREAKING"
    changed = [
        r for r in report["changes"] if r["kind"] == "sysv_return_state_violated"
    ]
    assert len(changed) == 1 and changed[0]["symbol"] == "entry"
    assert _STATE_NAMES[case] in changed[0]["description"]
    assert set(report["evidence_tiers"]) == {"elf"}
    for before, after in ((old, control), (new, new), (new, old)):
        assert all(
            r["kind"] != "sysv_return_state_violated"
            for r in _compare(tmp_path, before, after, "--depth", "binary")["changes"]
        )


def test_sysv_return_state_compositions(tmp_path: Path) -> None:
    """Compare all modeled violation sets with independently observed CPU state."""
    classes = tuple(_STATE_CASES)
    symbols = [f"entry_{key}" for key in range(32)]

    def provider(root: str, masks: list[int]) -> Path:
        functions = []
        for name, mask in zip(symbols, masks, strict=True):
            effects = [
                _STATE_CASES[case][0]
                for bit, case in enumerate(classes)
                if bit != 1 and mask & (1 << bit)
            ]
            effects.append("ret $8" if mask & 2 else "ret")
            body = "\n".join(effects)
            functions.append(_assembly(name, f"{body}\n.space 64-(.-{name}),0x90"))
        return _dso(tmp_path / root, "\n".join(functions), "-s", suffix=".S")

    old = provider("released", [0] * 32)
    new = provider("replacement", list(range(32)))
    observer = tmp_path / "observe.S"
    observer.write_text(
        _assembly(
            "observe",
            """
            push %r12
            push %rbx
            sub $24, %rsp
            mov %rsp, %r12
            mov $71, %ebx
            stmxcsr (%rsp)
            fnstcw 8(%rsp)
            cld
            call *%rdi
            xor %eax, %eax
            cmp %r12, %rsp
            setne %al
            shl $1, %eax
            mov %r12, %rsp
            xor %edx, %edx
            cmp $71, %rbx
            setne %dl
            or %edx, %eax
            stmxcsr 4(%rsp)
            mov (%rsp), %ecx
            xor 4(%rsp), %ecx
            test $0xffc0, %ecx
            setne %dl
            lea (%rax,%rdx,4), %eax
            fnstcw 10(%rsp)
            mov 8(%rsp), %cx
            cmp 10(%rsp), %cx
            setne %dl
            lea (%rax,%rdx,8), %eax
            pushfq
            pop %rcx
            cld
            test $1024, %ecx
            setne %dl
            shl $4, %edx
            or %edx, %eax
            ldmxcsr (%rsp)
            fldcw 8(%rsp)
            add $24, %rsp
            pop %rbx
            pop %r12
            ret
            """,
        ),
        encoding="utf-8",
    )
    declarations = "\n".join(f"void {name}(void);" for name in symbols)
    calls = "\n".join(f'printf("%u\\n", observe({name}));' for name in symbols)
    probe = _build(
        tmp_path / "probe",
        f"#include <stdio.h>\nunsigned observe(void (*)(void));\n{declarations}\n"
        f"int main(void) {{\n{calls}\nreturn 0;\n}}",
        str(observer),
        f"-L{old.parent}",
        "-lpilot",
        "-Wl,-z,now",
    )
    for library, expected in ((old, [0] * 32), (new, list(range(32)))):
        observed = _run(probe, library)
        assert observed.returncode == 0, observed.stderr
        assert [int(line) for line in observed.stdout.splitlines()] == expected
    report = _compare(tmp_path, old, new, "--depth", "binary")
    assert report["verdict"] == "BREAKING"
    assert set(report["evidence_tiers"]) == {"elf"}
    assert {
        change["symbol"]: change["new_value"]
        for change in report["changes"]
        if change["kind"] == "sysv_return_state_violated"
    } == {
        name: ", ".join(
            _STATE_NAMES[case] for bit, case in enumerate(classes) if key & (1 << bit)
        )
        for key, name in enumerate(symbols)
        if key
    }


def test_sysv_return_state_unknown_and_saved_snapshots(tmp_path: Path) -> None:
    pairs = {
        name: _dso(tmp_path / name, _assembly("entry", body), "-s", suffix=".S")
        for name, body in {
            "old": "ret",
            "new": "std; ret",
            "opaque": "jmp 1f; std; 1: ret",
            "padding": "ret; std",
        }.items()
    }
    for before, after in (("opaque", "new"), ("old", "opaque"), ("old", "padding")):
        assert all(
            r["kind"] != "sysv_return_state_violated"
            for r in _compare(
                tmp_path, pairs[before], pairs[after], "--depth", "binary"
            )["changes"]
        )
    snapshots = []
    for name in ("old", "new"):
        output = tmp_path / f"{name}.abicheck"
        run(
            abicheck_command("dump", pairs[name], "--depth", "binary", "-o", output),
            check=True,
            capture_output=True,
            timeout=60,
        )
        snapshots.append(output)
    report = _compare(tmp_path, snapshots[0], snapshots[1], "--depth", "binary")
    assert report["verdict"] == "BREAKING"
    assert any(r["kind"] == "sysv_return_state_violated" for r in report["changes"])


def test_elf_image_class_mismatch(tmp_path: Path) -> None:
    source = "int entry(void) { return 7; }"
    old = _dso(tmp_path / "old", source, "-nostdlib")
    control = _dso(tmp_path / "control", source, "-nostdlib", "-g")
    new = _dso(tmp_path / "new", source, "-m32", "-nostdlib")
    probe = _probe(
        tmp_path, old, "int entry(void); int main(void) { return entry() != 7; }"
    )
    assert _run(probe, old).returncode == _run(probe, control).returncode == 0
    broken = _run(probe, new)
    assert broken.returncode and "wrong ELF class: ELFCLASS32" in broken.stderr
    report = _compare(tmp_path, old, new, "--depth", "binary")
    assert report["verdict"] == "BREAKING"
    assert any(change["kind"] == "elf_machine_changed" for change in report["changes"])
    assert not any(
        change["kind"] == "elf_machine_changed"
        for change in _compare(tmp_path, old, control, "--depth", "binary")["changes"]
    )


def test_array_cookie_changes_user_pointer(tmp_path: Path) -> None:
    if not which("g++"):
        pytest.skip("needs G++ for the Itanium array-cookie control")
    header = """
#include <cstddef>
struct Item {
    int value;
    static void *operator new[](std::size_t);
    static void operator delete[](DELETE_ARGS);
};
extern "C" Item *allocate();
extern "C" void *allocation_base();
"""
    libs = {}
    for name, formals, count in (
        ("old", "void *", 3),
        ("control", "void *", 4),
        ("new", "void *, std::size_t", 3),
    ):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "api.h").write_text(
            header.replace("DELETE_ARGS", formals), encoding="utf-8"
        )
        libs[name] = _dso(
            directory,
            f"""
#include "api.h"
alignas(std::max_align_t) static unsigned char storage[128];
void *Item::operator new[](std::size_t) {{ return storage; }}
void Item::operator delete[]({formals}) {{}}
extern "C" Item *allocate() {{ return new Item[{count}]; }}
extern "C" void *allocation_base() {{ return storage; }}
""",
            suffix=".cpp",
        )
    old, control, new = (libs[name] for name in ("old", "control", "new"))
    probe = _build(
        tmp_path / "probe",
        '#include "api.h"\nint main() { return static_cast<void*>(allocate()) != allocation_base(); }',
        "-I",
        str(old.parent),
        "-L",
        str(old.parent),
        "-lpilot",
        suffix=".cpp",
    )
    assert _run(probe, old).returncode == _run(probe, control).returncode == 0
    assert _run(probe, new).returncode == 1
    flags = [
        "--depth",
        "headers",
        "--header",
        f"old={old.parent / 'api.h'}",
        "--header",
        f"new={new.parent / 'api.h'}",
        "--set",
        "compile.lang=c++",
    ]
    report = _compare(tmp_path, old, new, *flags)
    assert any(change["kind"] == "array_cookie_changed" for change in report["changes"])
    control_report = _compare(
        tmp_path,
        old,
        control,
        *(flag.replace(str(new.parent), str(control.parent)) for flag in flags),
    )
    assert not any(
        change["kind"] == "array_cookie_changed" for change in control_report["changes"]
    )
    for before, after in (
        (old, new),
        (_with_dwarf(tmp_path, old, ".cpp"), _with_dwarf(tmp_path, new, ".cpp")),
    ):
        assert not any(
            change["kind"] == "array_cookie_changed"
            for change in _compare(tmp_path, before, after, "--depth", "binary")[
                "changes"
            ]
        )


@pytest.mark.parametrize(
    ("old", "new", "probe_call", "symbol"),
    [
        (
            "int entry() { return 7; }",
            '[[gnu::abi_tag("v2")]] int entry() { return 7; }',
            "int entry(); int main() { return entry() != 7; }",
            "_Z5entryv",
        ),
        (
            "namespace api { inline namespace v1 { int entry() { return 7; } } }",
            "namespace api { inline namespace v2 { int entry() { return 7; } } }",
            "namespace api { inline namespace v1 { int entry(); } } int main() { return api::entry() != 7; }",
            "_ZN3api2v15entryEv",
        ),
    ],
    ids=("abi-tag", "inline-namespace"),
)
def test_cxx_linkage_name_contract(
    tmp_path: Path, old: str, new: str, probe_call: str, symbol: str
) -> None:
    if not which("g++"):
        pytest.skip("needs G++ for the Itanium name controls")
    left = _dso(tmp_path / "old", old, suffix=".cpp")
    control = _dso(tmp_path / "control", old, "-g", suffix=".cpp")
    right = _dso(tmp_path / "new", new, suffix=".cpp")
    probe = _build(
        tmp_path / "probe",
        probe_call,
        "-L",
        str(left.parent),
        "-lpilot",
        "-Wl,-z,now",
        suffix=".cpp",
    )
    assert _run(probe, left).returncode == _run(probe, control).returncode == 0
    broken = _run(probe, right)
    assert broken.returncode and f"undefined symbol: {symbol}" in broken.stderr
    report = _compare(tmp_path, left, right, "--depth", "binary")
    assert report["verdict"] == "BREAKING"
    assert (
        _compare(tmp_path, left, control, "--depth", "binary")["verdict"] != "BREAKING"
    )


def test_exported_object_extent_changes(tmp_path: Path) -> None:
    old = _dso(tmp_path / "old", "int storage[2];")
    control = _dso(tmp_path / "control", "int filler; int storage[2];")
    new = _dso(tmp_path / "new", "int storage[1];")
    probe = _build(
        tmp_path / "probe",
        r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <link.h>
int main(void) {
    void *library = dlopen("libpilot.so", RTLD_NOW | RTLD_LOCAL);
    if (!library) return 2;
    void *object = dlsym(library, "storage");
    Dl_info info;
    void *extra;
    if (!object || !dladdr1(object, &info, &extra, RTLD_DL_SYMENT)) return 3;
    const ElfW(Sym) *symbol = extra;
    return symbol->st_size != sizeof(int[2]);
}
""",
        "-ldl",
    )
    assert _run(probe, old).returncode == _run(probe, control).returncode == 0
    assert _run(probe, new).returncode == 1
    assert any(
        change["kind"] == "symbol_size_changed" and change["symbol"] == "storage"
        for change in _compare(tmp_path, old, new, "--depth", "binary")["changes"]
    )
    assert not any(
        change["kind"] == "symbol_size_changed" and change["symbol"] == "storage"
        for change in _compare(tmp_path, old, control, "--depth", "binary")["changes"]
    )


def test_scalar_storage_representation(tmp_path: Path) -> None:
    libs = {}
    for name, declaration, initializer in (
        ("old", "int", "7"),
        ("control", "int", "3 + 4"),
        ("new", "float", "7.0f"),
    ):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "api.h").write_text(
            f"extern {declaration} storage;", encoding="utf-8"
        )
        libs[name] = _dso(
            directory, f'#include "api.h"\n{declaration} storage = {initializer};'
        )
    old, control, new = (libs[name] for name in ("old", "control", "new"))
    probe = _build(
        tmp_path / "probe",
        r"""
#include <dlfcn.h>
#include <string.h>
int main(void) {
    void *h = dlopen("libpilot.so", RTLD_NOW | RTLD_LOCAL);
    if (!h) return 2;
    void *p = dlsym(h, "storage");
    if (!p) return 3;
    int value;
    memcpy(&value, p, sizeof(value));
    return value != 7;
}
""",
        "-ldl",
    )
    assert _run(probe, old).returncode == _run(probe, control).returncode == 0
    assert _run(probe, new).returncode == 1
    kind = "var_type_changed"
    assert not any(
        change["kind"] == kind
        for change in _compare(tmp_path, old, new, "--depth", "binary")["changes"]
    )
    old_debug = _with_dwarf(tmp_path, old, ".c")
    for candidate, changed in ((control, False), (new, True)):
        debug = _compare(
            tmp_path,
            old_debug,
            _with_dwarf(tmp_path, candidate, ".c"),
            "--depth",
            "binary",
        )
        headers = _compare(
            tmp_path,
            old,
            candidate,
            "--depth",
            "headers",
            "--header",
            f"old={old.parent / 'api.h'}",
            "--header",
            f"new={candidate.parent / 'api.h'}",
        )
        assert any(c["kind"] == kind for c in debug["changes"]) == changed
        assert any(c["kind"] == kind for c in headers["changes"]) == changed


def test_enclosing_tail_rounding_changes_stride(tmp_path: Path) -> None:
    libs = {}
    for name, attribute, value in (
        ("old", "", 11),
        ("control", "", 13),
        ("new", "__attribute__((aligned(16)))", 11),
    ):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "api.h").write_text(
            f"""
struct {attribute} record {{ unsigned a; char b; }};
extern struct record records[2];
struct record *second(void);
""",
            encoding="utf-8",
        )
        libs[name] = _dso(
            directory,
            f"""
#include "api.h"
struct record records[2] = {{{{{value}, 'x'}}, {{17, 'y'}}}};
struct record *second(void) {{ return &records[1]; }}
""",
        )
    old, control, new = (libs[name] for name in ("old", "control", "new"))
    probe = _build(
        tmp_path / "probe",
        r"""
#include "api.h"
#include <dlfcn.h>
#include <stdint.h>
int main(void) {
    void *h = dlopen("libpilot.so", RTLD_NOW | RTLD_LOCAL);
    if (!h) return 2;
    void *first = dlsym(h, "records");
    struct record *(*next)(void) = dlsym(h, "second");
    if (!first || !next) return 3;
    return (uintptr_t)next() - (uintptr_t)first != sizeof(struct record);
}
""",
        "-I",
        str(old.parent),
        "-ldl",
    )
    assert _run(probe, old).returncode == _run(probe, control).returncode == 0
    assert _run(probe, new).returncode == 1
    assert not any(
        change["kind"] == "type_size_changed"
        for change in _compare(tmp_path, old, new, "--depth", "binary")["changes"]
    )
    old_debug = _with_dwarf(tmp_path, old, ".c")
    for candidate, changed in ((control, False), (new, True)):
        report = _compare(
            tmp_path,
            old_debug,
            _with_dwarf(tmp_path, candidate, ".c"),
            "--depth",
            "binary",
        )
        assert (
            any(c["kind"] == "type_size_changed" for c in report["changes"]) == changed
        )
        assert not any(
            c["kind"] == "type_field_offset_changed" for c in report["changes"]
        )


def test_rtti_identity_is_shared_only_for_the_exported_type(tmp_path: Path) -> None:
    if not which("g++"):
        pytest.skip("needs G++ for the Itanium RTTI control")
    source = """
#include <typeinfo>
struct VIS Key { virtual ~Key() = default; };
extern "C" const std::type_info *identity() { return &typeid(Key); }
"""
    old = _dso(tmp_path / "old", source.replace("VIS", ""), suffix=".cpp")
    control = _dso(tmp_path / "control", source.replace("VIS", ""), "-g", suffix=".cpp")
    new = _dso(
        tmp_path / "new",
        source.replace("VIS", '[[gnu::visibility("hidden")]]'),
        suffix=".cpp",
    )
    probe = _build(
        tmp_path / "probe",
        """
#include <dlfcn.h>
#include <typeinfo>
struct Key { virtual ~Key() = default; };
int main() {
    void *h = dlopen("libpilot.so", RTLD_NOW | RTLD_LOCAL);
    if (!h) return 2;
    auto identity = reinterpret_cast<const std::type_info *(*)()>(dlsym(h, "identity"));
    if (!identity) return 3;
    return identity() != &typeid(Key);
}
""",
        "-Wl,--export-dynamic",
        "-ldl",
        suffix=".cpp",
    )
    assert _run(probe, old).returncode == _run(probe, control).returncode == 0
    assert _run(probe, new).returncode == 1
    assert _native_reachability(probe, old, new) == "BREAKING"
    report = _compare(tmp_path, old, new, "--depth", "binary")
    assert report["verdict"] == "BREAKING"
    assert any(c["symbol"] == "_ZTI3Key" for c in report["changes"])


def test_glibcxx_string_capacity_across_the_boundary(tmp_path: Path) -> None:
    if not which("g++"):
        pytest.skip("needs G++ and libstdc++ for the dual ABI control")
    source = r"""
#include <cstddef>
#include <new>
#include <string>
std::string public_string() { return "payload"; }
extern "C" int construct(void *storage, std::size_t capacity) {
    if (capacity < sizeof(std::string)) return 1;
    new (storage) std::string(public_string());
    return 0;
}
extern "C" void destroy(void *storage) {
    static_cast<std::string *>(storage)->~basic_string();
}
"""
    old = _dso(tmp_path / "old", source, "-D_GLIBCXX_USE_CXX11_ABI=0", suffix=".cpp")
    control = _dso(
        tmp_path / "control", source, "-D_GLIBCXX_USE_CXX11_ABI=0", "-g", suffix=".cpp"
    )
    new = _dso(tmp_path / "new", source, "-D_GLIBCXX_USE_CXX11_ABI=1", suffix=".cpp")
    probe = _build(
        tmp_path / "probe",
        r"""
#include <string>
extern "C" int construct(void *, std::size_t);
extern "C" void destroy(void *);
int main() {
    alignas(std::string) unsigned char storage[sizeof(std::string)];
    if (int error = construct(storage, sizeof(storage))) return error;
    destroy(storage);
}
""",
        "-D_GLIBCXX_USE_CXX11_ABI=0",
        "-L",
        str(old.parent),
        "-lpilot",
        suffix=".cpp",
    )
    assert _run(probe, old).returncode == _run(probe, control).returncode == 0
    assert _run(probe, new).returncode == 1
    assert _native_reachability(probe, old, new) == "BREAKING"
    report = _compare(tmp_path, old, new, "--depth", "binary")
    assert any(c["kind"] == "glibcxx_dual_abi_changed" for c in report["changes"])


@pytest.mark.parametrize("compiler", ["gcc", "clang"])
def test_saved_register_matrix(tmp_path: Path, compiler: str) -> None:
    """Each export tests a different combination, with one shared frozen probe."""
    if not which(compiler):
        pytest.skip(f"{compiler} unavailable")
    from tests._joint_return import build_matrix, expected_reports

    libraries, main, masks = build_matrix(tmp_path, compiler)
    old = libraries["old"]
    probe = _build(
        tmp_path / "probe",
        _assembly("main", "\n".join(main)) + '.section .rodata\nfmt: .asciz "%d\\n"\n',
        "-L",
        str(old.parent),
        "-lpilot",
        "-Wl,-z,now",
        suffix=".S",
    )
    assert len({lib.read_bytes() for lib in libraries.values()}) == len(libraries)
    for name, library in libraries.items():
        result = _run(probe, library)
        assert result.returncode == 0, result.stderr
        assert list(map(int, result.stdout.split())) == masks[name]
    # A missing control observation would also suppress the finding.
    # Demand a measured preserving control by using it as the baseline too.
    for before, name, breaks in (
        ("old", "new", True),
        ("old", "control", False),
        ("control", "new", True),
        ("partial", "new", True),  # simultaneous repair and regression
        ("single", "new", True),  # only one unrelated old loss
        ("partial", "all", True),  # earlier failures persist
        ("partial", "control", False),
        ("all", "new", False),
    ):
        report = _compare(
            tmp_path, libraries[before], libraries[name], "--depth", "binary"
        )
        assert (report["verdict"] == "BREAKING") == breaks
        actual = [
            (c["kind"], c["symbol"], c["old_value"], c["new_value"], c["description"])
            for c in report["changes"]
            if c["kind"] == "sysv_return_state_violated"
        ]
        expected = (
            expected_reports(partial=before in {"partial", "single"}) if breaks else []
        )
        assert sorted(actual) == sorted(expected)


@pytest.mark.parametrize("compiler", ["g++", "clang++"])
def test_versioned_tls_alias_initialization(tmp_path: Path, compiler: str) -> None:
    """A write at first use must reach both public names in each TLS block."""
    if not which(compiler):
        pytest.skip(f"{compiler} unavailable")
    version = tmp_path / "exports.map"
    version.write_text(
        "V1 { global: counter; mirror; touch; local: *; };\n", encoding="utf-8"
    )
    providers = []
    for name, declaration, seed in (
        ("old", 'extern __thread int mirror __attribute__((alias("counter")));', 7),
        (
            "control",
            'extern __thread int mirror __attribute__((alias("counter")));',
            19,
        ),
        ("new", "__thread int mirror;", 7),
    ):
        directory = tmp_path / name
        directory.mkdir()
        unit = directory / "pilot.cpp"
        unit.write_text(
            'extern "C" {\n__thread int counter;\n'
            + declaration
            + "\nint touch() { static thread_local int once = (counter = "
            + str(seed)
            + "); return once; }\n}\n",
            encoding="utf-8",
        )
        provider = directory / "libpilot.so"
        run(
            [
                compiler,
                "-std=c++17",
                "-O1",
                "-fPIC",
                "-shared",
                "-s",
                str(unit),
                f"-Wl,--version-script={version}",
                "-Wl,-soname,libpilot.so",
                "-o",
                str(provider),
            ],
            check=True,
            timeout=30,
        )
        providers.append(provider)
    old, control, new = providers
    assert old.read_bytes() != control.read_bytes()
    probe = _build(
        tmp_path / "probe",
        r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <link.h>
#include <pthread.h>
static void *handles[2];
static int check(void) {
    int fail = 0;
    for (int i=0; i<2; ++i) {
        int *a = dlvsym(handles[i], "counter", "V1");
        int *b = dlvsym(handles[i], "mirror", "V1");
        int (*touch)(void) = dlvsym(handles[i], "touch", "V1");
        if (!a || !b || !touch || *a || *b) return 2;
        int seed = touch();
        if (!seed || *a != seed) return 3;
        if (a != b || *b != seed) fail = 1;
        *a = 42;
        if (touch() != seed || *a != 42) return 4;
        if (*b != 42) fail = 1;
    }
    return fail;
}
static void *worker(void *p) { *(int *)p = check(); return 0; }
int main(void) {
    handles[0] = dlopen("libpilot.so", RTLD_NOW|RTLD_LOCAL);
    handles[1] = dlmopen(LM_ID_NEWLM,"libpilot.so", RTLD_NOW|RTLD_LOCAL);
    if (!handles[0] || !handles[1]) return 5;
    int main_result = check(), other = -1;
    pthread_t t;
    if (pthread_create(&t,0,worker,&other) || pthread_join(t,0)) return 6;
    return main_result == other ? other : 7;
}
""",
        "-ldl",
        "-pthread",
    )
    assert [_run(probe, p).returncode for p in providers] == [0, 0, 1]
    broken = _compare(tmp_path, old, new, "--depth", "binary")
    preserved = _compare(tmp_path, old, control, "--depth", "binary")
    assert broken["verdict"] == "BREAKING"
    assert preserved["verdict"] != "BREAKING"
    assert not any(
        c["kind"] == "exported_object_alias_changed" for c in preserved["changes"]
    )
    changes = [
        (c["symbol"], c["old_value"], c["new_value"], c["description"])
        for c in broken["changes"]
        if c["kind"] == "exported_object_alias_changed"
    ]
    assert sorted(changes) == [
        (
            name,
            "counter@V1, mirror@V1",
            name,
            f"Exported object storage aliases changed for {name} (counter@V1, mirror@V1 → {name})",
        )
        for name in ("counter@V1", "mirror@V1")
    ]


def test_new_sysv_loss_despite_existing_violation(tmp_path: Path) -> None:
    # This caller can tolerate loss of RBX and relies only on R12.
    libraries = [
        _dso(tmp_path / name, _assembly("entry", text), "-s", suffix=".S")
        for name, text in (
            ("old", "xor %ebx,%ebx; nop; nop; nop; ret"),
            ("new", "xor %ebx,%ebx; xor %r12d,%r12d; ret"),
            ("control", "mov $1,%ebx; ret"),
        )
    ]
    old, new, control = libraries
    probe = _build(
        tmp_path / "probe",
        _assembly(
            "main",
            """
        push %rbx
        push %r12
        sub $8,%rsp
        mov $17,%r12d
        call entry@PLT
        xor %eax,%eax
        cmp $17,%r12
        setne %al
        add $8,%rsp
        pop %r12
        pop %rbx
        ret
        """,
        ),
        "-L",
        str(old.parent),
        "-lpilot",
        "-Wl,-z,now",
        suffix=".S",
    )
    assert [_run(probe, library).returncode for library in libraries] == [0, 1, 0]
    assert len({library.read_bytes() for library in libraries}) == 3
    for before, after in ((old, control), (new, control)):
        assert (
            _compare(tmp_path, before, after, "--depth", "binary")["verdict"]
            != "BREAKING"
        )
    report = _compare(tmp_path, old, new, "--depth", "binary")
    assert report["verdict"] == "BREAKING"
    assert [
        (c["old_value"], c["new_value"], c["description"])
        for c in report["changes"]
        if c["kind"] == "sysv_return_state_violated"
    ] == [
        ("preserved: R12", "R12", "SysV return state no longer preserved by entry: R12")
    ]


def test_sysv_return_all_pairs_match_lean() -> None:
    from abicheck.compare.sysv_return import return_operands
    from tests._joint_return import expected_reports

    tables = [
        [None, *((old, new) for _, _, old, new, _ in expected_reports(partial=partial))]
        for partial in (False, True)
    ]
    seen = set()
    for old in range(2048):
        assert return_operands(old, None) is None
        assert return_operands(None, old) is None
        table = tables[bool(old)]
        for new in range(2048):
            # Subtract the losses already present in the baseline.
            want = table[new - (old & new)]
            assert return_operands(old, new) == want, (old, new)
            seen.add(want)
    assert len(seen) == 4094
