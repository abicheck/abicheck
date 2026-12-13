# SPDX-License-Identifier: Apache-2.0
"""Generate a Rust cdylib and its cbindgen C declarations."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .c_abi_l2_probe import frozen_register_client

_SOURCE = """\
use std::ffi::c_int;

#[repr(C)]
pub struct Packet {{
    {fields}
}}

pub struct State {{
    value: c_int,
    _padding: [u8; {padding}],
}}

const _: [(); {state_size}] = [(); std::mem::size_of::<State>()];
const _: [(); 8] = [(); std::mem::size_of::<Packet>()];

static STATE: State = State {{ value: 17, _padding: [0; {padding}] }};

#[no_mangle]
pub unsafe extern "C" fn read_left(packet: *const Packet) -> c_int {{
    unsafe {{ (*packet).left }}
}}

#[no_mangle]
pub extern "C" fn saved_state() -> *const State {{
    &STATE
}}

#[no_mangle]
pub unsafe extern "C" fn state_value(state: *const State) -> c_int {{
    unsafe {{ (*state).value }}
}}
"""

_CLIENT = """\
int main(void) {
    Packet packet = { .left = 17, .right = 29 };
    if (state_value(saved_state()) != 17)
        return 1;
    return read_left(&packet);
}
"""


def build_rust(folder: Path, variant: str) -> str:
    """Use the same Rust source for the provider and authoritative C header."""
    fields = ("right", "left") if variant == "field_order" else ("left", "right")
    padding = 48 if variant == "private_layout" else 24
    (folder / "api.rs").write_text(
        _SOURCE.format(
            fields="\n    ".join(f"pub {field}: c_int," for field in fields),
            padding=padding,
            state_size=4 + padding,
        )
    )
    _compile_rust(folder)
    return _CLIENT


_AGGREGATE_SOURCE = """\
#[repr(C)]
pub struct Packet {{
    pub value: {lane},
}}

const _: [(); 8] = [(); std::mem::size_of::<Packet>()];
const _: [(); 8] = [(); std::mem::align_of::<Packet>()];

#[no_mangle]
pub extern "C" fn entry(packet: Packet) -> i32 {{
    {body}
}}
"""


def build_rust_aggregate(folder: Path, variant: str) -> tuple[str, dict[str, str]]:
    changed = variant == "break"
    lane = "f64" if changed else "i64"
    first, second = ("17.0", "29.0") if changed else ("17", "29")
    body = (
        "match packet.value { 17 => 17, 29 => 29, _ => 99 }"
        if variant == "control"
        else f"if packet.value == {first} {{ 17 }} else if packet.value == {second} {{ 29 }} else {{ 99 }}"
    )
    (folder / "api.rs").write_text(_AGGREGATE_SOURCE.format(lane=lane, body=body))
    _compile_rust(folder, emit_ir=True)
    ir = (folder / "provider.ll").read_text()
    slot = "double" if changed else "i64"
    definition = re.search(rf"^define [^\n]*i32 @entry\({slot}\b[^\n]*", ir, re.M)
    if definition is None:
        raise ValueError(
            f"{folder}: rustc did not lower the public C argument to {slot}"
        )
    client = (
        '_Static_assert(sizeof(Packet) == 8 && _Alignof(Packet) == 8, "Rust C layout");\n'
        + frozen_register_client(
            (
                "movl $17, %edi",
                "movabsq $0x403d000000000000, %rax",
                "movq %rax, %xmm0",
            ),
            (),
        )
    )
    return client, {"rust_llvm_signature": definition[0]}


def _compile_rust(folder: Path, *, emit_ir: bool = False) -> None:
    subprocess.run(
        ["cbindgen", "--lang", "c", "--output", "api.h", "api.rs"],
        cwd=folder,
        check=True,
    )
    output = (
        ["--emit=link=libbridge.so,llvm-ir=provider.ll"]
        if emit_ir
        else ["-o", "libbridge.so"]
    )
    subprocess.run(
        [
            "rustc",
            "--edition=2021",
            "--crate-type=cdylib",
            "-C",
            "panic=abort",
            "-C",
            "strip=symbols",
            "api.rs",
            *output,
        ],
        cwd=folder,
        check=True,
    )
