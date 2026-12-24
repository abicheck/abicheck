# SPDX-License-Identifier: Apache-2.0
"""Build and compare LLVM bitcode pairs that change only the module ABI."""

import argparse
import json
import shutil
from pathlib import Path
from typing import Any

from abiforge.checkers import warm_cli
from abiforge.checkers.tools import run_tool

_OLD = """
target datalayout = "e-p:64:64-i64:64"
target triple = "x86_64-unknown-linux-gnu"

%inner = type { i32 }
%outer = type { [2 x %inner], i32 }
@storage = global %outer zeroinitializer
%fields = type { i64, i32 }
@reordered = global [1 x %fields] zeroinitializer
@opaque_pointer = global ptr null

@payload = global i8 0
@gone_object = global i64 0
@private_data = internal global i64 0
@qualified = global i8 0
@aligned = global i32 0, align 8
@threaded = global i8 0
@stronger = weak global i8 0
@hidden_data = global i8 0
@exported_data = hidden global i8 0
@constant_value = constant i128 18446744073709551616
@floating_value = constant double 0x7FF8000000000001
@compound_value = constant { i32, [2 x i8] } { i32 1, [2 x i8] c"ab" }
@mutable_literal = global i32 1
@symbolic_initializer = constant ptr @set
@set = global i32 0
@other_set = global i32 0
@"message old" = internal addrspace(2) constant [4 x i8] c"a@bc"
@changed_message = private constant [3 x i8] c"abc"
@cast_target = external addrspace(1) global i32
@other_target = external addrspace(1) global i32
@offload = constant { ptr addrspace(4), ptr addrspace(2) } {
    ptr addrspace(4) addrspacecast (ptr addrspace(1) @cast_target to ptr addrspace(4)),
    ptr addrspace(2) @"message old"
}
@message_only = constant ptr addrspace(2) @"message old"
@message_value = constant ptr @changed_message
@private_seed = internal global i32 4
@seed_reference = constant ptr @private_seed
@literal_to_symbol = constant ptr null

define i8 @argument(i8 signext %value) { ret i8 %value }
define signext i8 @result(i8 %value) { ret i8 %value }
define fastcc void @convention() { ret void }
define weak void @removed() { ret void }
define internal void @local() { ret void }
define %outer @nested_result() { ret %outer zeroinitializer }
define void @nested_byval(ptr byval(%outer) %value) { ret void }
define void @nested_sret(ptr sret(%outer) %value) { ret void }
define void @plain_pointer(ptr %value) { ret void }
define void @weaker() { ret void }
define void @hidden_function() { ret void }
define hidden void @exported_function() { ret void }
"""
_NEW = """
target datalayout = "e-p:64:64-i64:64"
target triple = "x86_64-unknown-linux-gnu"

%inner = type { i64 }
%outer = type { [2 x %inner], i32 }
@storage = global %outer zeroinitializer
%fields = type { i32, i64 }
@reordered = global [1 x %fields] zeroinitializer
@opaque_pointer = global ptr null

@payload = global i16 0
@added_object = global i64 0
@qualified = constant i8 0
@aligned = global i32 0, align 4
@threaded = thread_local global i8 0
@stronger = global i8 0
@hidden_data = hidden global i8 0
@exported_data = global i8 0
@constant_value = constant i128 18446744073709551617
@floating_value = constant double 0x7FF8000000000002
@compound_value = constant { i32, [2 x i8] } { i32 1, [2 x i8] c"ac" }
@mutable_literal = global i32 2
@symbolic_initializer = constant ptr @other_set
@set = global i32 0
@other_set = global i32 0
@"message new" = internal addrspace(2) constant [4 x i8] c"a@bc"
@changed_data = private constant [3 x i8] c"abd"
@cast_target = external addrspace(1) global i32
@other_target = external addrspace(1) global i32
@offload = constant { ptr addrspace(4), ptr addrspace(2) } {
    ptr addrspace(4) addrspacecast (ptr addrspace(1) @other_target to ptr addrspace(4)),
    ptr addrspace(2) @"message new"
}
@message_only = constant ptr addrspace(2) @"message new"
@message_value = constant ptr @changed_data
@renamed_seed = internal global i32 5
@seed_reference = constant ptr @renamed_seed
@literal_to_symbol = constant ptr @set

define i8 @argument(i8 zeroext %value) { ret i8 %value }
define zeroext i8 @result(i8 %value) { ret i8 %value }
define coldcc void @convention() { ret void }
define void @added() { ret void }
define %outer @nested_result() { ret %outer zeroinitializer }
define void @nested_byval(ptr byval(%outer) %value) { ret void }
define void @nested_sret(ptr sret(%outer) %value) { ret void }
define void @plain_pointer(ptr %value) { ret void }
define weak void @weaker() { ret void }
define hidden void @hidden_function() { ret void }
define void @exported_function() { ret void }
"""
EXPECTED = {
    ("calling_convention_changed", "convention"),
    ("func_added", "added"),
    ("func_params_changed", "argument"),
    ("func_params_changed", "nested_byval"),
    ("func_params_changed", "nested_sret"),
    ("func_removed", "removed"),
    ("func_return_changed", "result"),
    ("func_return_changed", "nested_result"),
    ("func_export_added", "exported_function"),
    ("func_visibility_changed", "hidden_function"),
    ("symbol_binding_changed", "weaker"),
    ("symbol_binding_strengthened", "stronger"),
    ("var_added", "added_object"),
    ("var_alignment_changed", "aligned"),
    ("var_became_const", "qualified"),
    ("var_export_added", "exported_data"),
    ("var_removed", "gone_object"),
    ("var_type_changed", "payload"),
    ("var_type_changed", "reordered"),
    ("var_type_changed", "storage"),
    ("var_type_changed", "threaded"),
    ("var_value_changed", "constant_value"),
    ("var_value_changed", "floating_value"),
    ("var_value_changed", "compound_value"),
    ("var_value_changed", "mutable_literal"),
    ("var_value_changed", "symbolic_initializer"),
    ("var_value_changed", "offload"),
    ("var_value_changed", "message_value"),
    ("var_value_changed", "seed_reference"),
    ("var_value_changed", "literal_to_symbol"),
    ("var_visibility_changed", "hidden_data"),
}

SPIR_VISIBILITY = {
    side: (
        'target triple = "spir64-unknown-unknown"\n'
        f"@data = {visibility}addrspace(1) global i32 0\n"
        f"define {visibility}spir_func void @entry() {{ ret void }}\n"
    )
    for side, visibility in (("old", ""), ("new", "hidden "))
}

SPIR_IMPORTS = {
    side: (
        'target triple = "spir64-unknown-unknown"\n'
        'target datalayout = "e-i64:64-n8:16:32:64-G1"\n'
        f"@device_state = external addrspace(1) global [{width} x i32], align 4\n"
        f"@unused_state = external addrspace(1) global {unused_type}\n"
        f"declare spir_func i16 @device_dependency(i16 {extension})\n"
        f"declare spir_func void @unused_dependency({unused_type})\n"
        "declare i16 @llvm.ctpop.i16(i16)\n"
        "define spir_func i16 @entry(i16 %value) {\n"
        "    %state = load i32, ptr addrspace(1) @device_state, align 4\n"
        "    %narrow = trunc i32 %state to i16\n"
        "    %input = add i16 %value, %narrow\n"
        "    %count = call i16 @llvm.ctpop.i16(i16 %input)\n"
        f"    %result = call spir_func i16 @device_dependency(i16 {extension} %count)\n"
        "    ret i16 %result\n"
        "}\n"
    )
    for side, extension, unused_type, width in (
        ("old", "signext", "i16", 2),
        ("new", "zeroext", "i32", 3),
    )
}
EXPECTED_IMPORTS = {
    ("func_params_changed", "device_dependency"),
    ("var_type_changed", "device_state"),
}


def replay(out: Path, llvm_as: str) -> dict[str, Any]:
    return _replay_pair(out, llvm_as, {"old": _OLD, "new": _NEW}, EXPECTED)


def replay_imports(out: Path, llvm_as: str) -> dict[str, Any]:
    return _replay_pair(out, llvm_as, SPIR_IMPORTS, EXPECTED_IMPORTS)


def _replay_pair(
    out: Path,
    llvm_as: str,
    sources: dict[str, str],
    expected: set[tuple[str, str]],
) -> dict[str, Any]:
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    checker = warm_cli.command()
    modules = []
    snapshots = []
    for side, source in sources.items():
        ir = out / f"{side}.ll"
        ir.write_text(source)
        module = out / f"{side}.bc"
        fill = run_tool(
            [llvm_as, str(ir), "-o", str(module)],
            out / f"{side}-assemble.log",
            timeout=30,
        )
        if fill.exit != 0:
            raise RuntimeError(f"Failed assembling {ir}: {fill.to_json()}")
        modules.append(str(module))
        snapshot = out / f"{side}.json"
        dumped = run_tool(
            [*checker, "dump", str(module), "-o", str(snapshot)],
            out / f"{side}-dump.log",
            timeout=60,
        )
        if dumped.exit != 0:
            raise RuntimeError(f"Failed extracting {module}: {dumped.to_json()}")
        snapshots.append(str(snapshot))

    results = {}
    for mode, inputs in (("live", modules), ("stored", snapshots)):
        report = out / f"{mode}.json"
        compared = run_tool(
            [*checker, "compare", *inputs, "-o", f"json={report}"],
            out / f"{mode}.log",
            timeout=60,
        )
        findings = (
            {
                (c["kind"], c["symbol"])
                for c in json.loads(report.read_text())["changes"]
            }
            if report.is_file()
            else set()
        )
        results[mode] = {
            "matches": compared.exit == 4 and findings == expected,
            "findings": sorted(findings),
            "comparison": compared.to_json(),
        }
    (out / "receipt.json").write_text(json.dumps(results, indent=2) + "\n")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--llvm-as", default="llvm-as")
    parser.add_argument("--imports", action="store_true", help="compare SPIR imports")
    args = parser.parse_args()
    llvm_as = shutil.which(args.llvm_as)
    if not llvm_as:
        parser.error(f"assembler not found: {args.llvm_as}")
    run = replay_imports if args.imports else replay
    return int(not all(row["matches"] for row in run(args.out, llvm_as).values()))


if __name__ == "__main__":
    raise SystemExit(main())
