# SPDX-License-Identifier: Apache-2.0
"""Source and independent observations for a native C ABI fixture."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Probe:
    header: str
    body: str
    client: str = "int main(void) { return witness(); }\n"
    # For incompatible call signatures, inspect the compiler's lowering.
    # The frozen caller only invokes the stable witness function.
    ir_check: tuple[str, str, bool] | None = None
    flags: tuple[str, ...] = ()
