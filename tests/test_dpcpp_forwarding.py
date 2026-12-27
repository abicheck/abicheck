"""DPC++ forwarding operands remain scoped when replaying compile records."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from abicheck.buildsource.adapters.compile_db import CompileDbAdapter
from abicheck.buildsource.header_compile_context import _context_flags
from abicheck.buildsource.source_extractors.compile_action import parse_gnu_operands
from abicheck.buildsource.source_extractors.compile_invocation import (
    parse_compile_invocation,
    replayed_tokens_for,
)
from abicheck.extract.dpcpp_forwarding import dpcpp_frontend_macros
from abicheck.header_conditionals import defines_from_flags

CPU = "-Xsycl-target-frontend=spir64_x86_64"


@pytest.mark.parametrize("selector", [CPU, "-Xsycl-target-frontend"])
def test_compile_db_separates_global_defines_and_keeps_replay_order(tmp_path, selector):
    ordered = [
        selector,
        "-DORDER=1",
        "-D",
        "ORDER=2",
        selector,
        "-UDEVICE",
        selector,
        "-DDEVICE=12",
    ]
    path = tmp_path / "compile_commands.json"
    path.write_text(
        json.dumps(
            [
                {
                    "directory": str(tmp_path),
                    "file": "a.cpp",
                    "arguments": ["icpx", "-fsycl", *ordered, "-c", "a.cpp"],
                }
            ]
        )
    )
    (unit,) = CompileDbAdapter(path).collect().compile_units
    assert unit.defines == {"ORDER": "2"}
    assert not unit.undefines
    assert defines_from_flags(ordered) == {"ORDER"}

    # Older compile records may carry the forwarded macro in the host fields.
    legacy = replace(
        unit,
        defines={**unit.defines, "DEVICE": "12"},
        undefines=["DEVICE"],
        abi_relevant_flags=[*unit.abi_relevant_flags, "-DDEVICE=12", "-UDEVICE"],
    )
    expected = [
        selector,
        "-DORDER=1",
        "-DORDER=2",
        selector,
        "-UDEVICE",
        selector,
        "-DDEVICE=12",
    ]
    for compile_unit in (unit, legacy):
        assert not parse_compile_invocation(compile_unit).defines
        # The macros of icpx's own default ``-O2`` follow the recorded ones.
        defaults = ["-U__NO_INLINE__", "-D__OPTIMIZE__=1", "-U__OPTIMIZE_SIZE__"]
        replayed = replayed_tokens_for(compile_unit)
        assert replayed == ["-fsycl", *expected, *defaults]
        assert _context_flags(compile_unit) == ["-fsycl", *expected]


@pytest.mark.parametrize(
    "operand",
    [
        "-Idevice",
        "-fplugin=plugin.so",
        "@device.rsp",
        "-DVALUE=1 -fpass-plugin=plugin.so",
    ],
)
def test_unsupported_forwarding_cannot_enter_replay(operand):
    forwarded = dpcpp_frontend_macros([CPU, operand, "-DHOST=2"])
    assert forwarded.unsupported
    assert forwarded.argv == ()


def test_forwarded_operand_is_not_a_host_input():
    result = parse_gnu_operands([CPU, "device-input.cpp", "host.cpp", "-o", "a.out"])
    assert [source.source for source in result.operands] == ["host.cpp"]
