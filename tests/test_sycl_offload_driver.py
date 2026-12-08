"""Preserve Intel offload and kernel-naming options through build extraction."""

from pathlib import Path

import pytest

from abicheck.buildsource.adapters.adapter_shared import (
    derive_build_options,
    extract_abi_relevant_flags,
)
from abicheck.buildsource.build_diff import diff_build_evidence
from abicheck.buildsource.build_evidence import BuildEvidence, BuildOption, CompileUnit
from abicheck.buildsource.source_extractors import (
    build_clang_command,
    build_clang_macro_command,
)
from abicheck.extract.headers.clang_header_argv import (
    HeaderCompileContext,
    render_clang_header_argv,
)
from abicheck.model.change_catalog.kinds import ChangeKind

_ALLOW = "-fsycl-unnamed-lambda"
_REQUIRE = "-fno-sycl-unnamed-lambda"


@pytest.mark.parametrize("legacy", [False, True], ids=["current", "legacy"])
@pytest.mark.parametrize(
    ("new_flags", "expected"),
    [
        ((_ALLOW,), []),
        ((_ALLOW, _REQUIRE), [(_ALLOW, _REQUIRE)]),
    ],
)
def test_kernel_lambda_naming_compares_the_effective_option(
    legacy, new_flags, expected
):
    def evidence(*flags: str) -> BuildEvidence:
        argv = ["icpx", "-fsycl", *flags, "-c", "a.cpp"]
        unit = CompileUnit(
            id="tu",
            source="a.cpp",
            language="CXX",
            argv=argv,
            abi_relevant_flags=extract_abi_relevant_flags(argv),
        )
        command = build_clang_command(unit, Path("a.cpp"), clang_bin="icpx")
        assert tuple(flag for flag in command if flag in (_ALLOW, _REQUIRE)) == flags
        return BuildEvidence(
            compile_units=[unit], build_options=derive_build_options([unit])
        )

    old = evidence(_REQUIRE, _ALLOW)
    if legacy:
        old.build_options.append(
            BuildOption(_REQUIRE, _REQUIRE, abi_relevant=True, raw=_REQUIRE)
        )
    changes = diff_build_evidence(old, evidence(*new_flags))
    assert all(
        item.kind is ChangeKind.ABI_RELEVANT_BUILD_FLAG_CHANGED
        and item.symbol == f"build-option:{_ALLOW}"
        for item in changes
    )
    assert [(item.old_value, item.new_value) for item in changes] == expected


def test_legacy_kernel_lambda_option_can_be_read_without_compile_units():
    old = BuildEvidence(
        build_options=[BuildOption(_REQUIRE, _REQUIRE, abi_relevant=True)]
    )
    new = BuildEvidence(
        build_options=[BuildOption(_ALLOW, _REQUIRE, abi_relevant=True)]
    )
    assert diff_build_evidence(old, new) == []


@pytest.mark.parametrize(
    "selector", [None, "--offload-host-only", "--offload-device-only"]
)
def test_source_replay_preserves_offload_context(selector):
    flags = ["-fsycl", "--offload-new-driver"]
    if selector:
        flags.append(selector)
    argv = ["icpx", *flags, "-c", "a.cpp"]
    unit = CompileUnit(
        id="cu://a.cpp",
        source="a.cpp",
        language="CXX",
        argv=argv,
        abi_relevant_flags=extract_abi_relevant_flags(argv),
    )
    for build in (build_clang_command, build_clang_macro_command):
        command = build(unit, Path("a.cpp"), clang_bin="icpx")
        assert "--offload-new-driver" in command
        assert command.count(selector or "--offload-host-only") == 1
        assert "-fsycl-host-only" not in command
        if selector == "--offload-device-only":
            assert "--offload-host-only" not in command


@pytest.mark.parametrize(
    "flags,expected",
    [
        (["--offload-new-driver"], "--offload-host-only"),
        (["--offload-new-driver", "--no-offload-new-driver"], "-fsycl-host-only"),
    ],
)
def test_l2_host_uses_the_selected_driver(flags, expected):
    context = HeaderCompileContext(
        cc_bin="icpx", dpcpp_host_context=True, gcc_option_tokens=tuple(flags)
    )
    assert expected in render_clang_header_argv(context, Path("headers.hpp"))
