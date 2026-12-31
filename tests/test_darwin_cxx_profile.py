# SPDX-License-Identifier: Apache-2.0
"""The Mach-O C++ corpus uses the current Itanium call ABI throughout."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from abiforge.model.config import Toolchain, default_config
from abiforge.model.seeds import SEED_BY_NAME
from abiforge.run import harness


@pytest.mark.parametrize("family", ["gcc", "clang", "apple-clang"])
@pytest.mark.parametrize("reader", ["castxml", "clang"])
@pytest.mark.parametrize("lang", ["c", "c++"])
def test_darwin_current_abi_is_selected_only_on_clang_cxx_drivers(
    family: str, reader: str, lang: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tc = Toolchain(family, 19, "cc", "c++", "arm64")
    seed = SEED_BY_NAME["cxx_common" if lang == "c++" else "c_core"]
    config = default_config(lang, tc).with_(
        header_backend=reader, platform=("darwin", "macho"), stripped=True
    )
    monkeypatch.setattr(harness, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(
        harness, "_compile_library", lambda *args: tmp_path / "libedit.so"
    )
    cmd = harness.compile_cmd(tc, config.std, config.flags, debug=False)
    options = harness.build_library(seed, config, tmp_path).gcc_options.split()
    flag = "-fclang-abi-compat=latest"
    assert (flag in cmd) == (lang == "c++" and family != "gcc")
    assert (flag in options) == (lang == "c++")
    monkeypatch.setattr(harness, "sys", SimpleNamespace(platform="linux"))
    assert flag not in harness.compile_cmd(tc, config.std, config.flags, debug=False)
    linux = config.with_(platform=("linux", "elf"))
    assert flag not in harness.build_library(seed, linux, tmp_path).gcc_options.split()
