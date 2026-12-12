# SPDX-License-Identifier: Apache-2.0
"""Generate a Rust cdylib and its cbindgen C declarations."""

from __future__ import annotations

import subprocess
from pathlib import Path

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
    subprocess.run(
        ["cbindgen", "--lang", "c", "--output", "api.h", "api.rs"],
        cwd=folder,
        check=True,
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
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    return _CLIENT
