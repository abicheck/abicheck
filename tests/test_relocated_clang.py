# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import pytest

from abicheck.comparability import (
    check_contracts_comparable,
    compute_extraction_contract,
)
from abicheck.errors import ProfileMismatchError
from abicheck.model import AbiSnapshot


@pytest.mark.parametrize(
    ("new_digest", "new_target", "comparable"),
    [
        ("a" * 64, "x86_64", True),
        ("b" * 64, "x86_64", False),
        ("", "x86_64", False),
        ("a" * 64, "aarch64", False),
    ],
)
@pytest.mark.parametrize("probe_upgrade", [False, True])
def test_relocated_clang_version_banner(
    new_digest, new_target, comparable, probe_upgrade
):
    import json

    def snapshot(path, digest, target):
        banner = f"clang version 18.1.3\nTarget: {target}\nInstalledDir: {path}"
        contract = compute_extraction_contract(
            l2_frontend_ran=True,
            compiler_family="clang",
            language_standard="c++:probed:__cplusplus=201703L"
            if probe_upgrade and path == "/opt/bin"
            else "c++",
            compiler_version=json.dumps(["clang", banner, banner]),
        )
        return AbiSnapshot(
            library="libfoo.so",
            version="1",
            contract=contract,
            ast_toolchain={"compiler_sha256": digest},
        )

    old = snapshot("/usr/bin", "a" * 64, "x86_64")
    new = snapshot("/opt/bin", new_digest, new_target)
    if comparable:
        check_contracts_comparable(old, new)
    else:
        with pytest.raises(ProfileMismatchError):
            check_contracts_comparable(old, new)


@pytest.mark.parametrize(
    "identity",
    [
        None,
        "not json",
        "{}",
        '["gcc", "a", "b"]',
        '["clang", "a"]',
        '["clang", null, "b"]',
        '["clang", "version", "version"]',
        '["clang", "v\\nInstalledDir: relative", "version"]',
        '["clang", "v\\nInstalledDir: /bin\\nTarget: other", "version"]',
        # The second banner is valid, so only the first can make it fail.
        '["clang", "v\\nInstalledDir: /a/bin\\nConfiguration file: /etc/x.cfg", "v\\nInstalledDir: /ok"]',
        '["clang", "v\\nInstalledDir: /a/bin\\nConfiguration file: /a/binx.cfg", "v\\nInstalledDir: /ok"]',
        '["clang", "v\\nInstalledDir: /a/b/c\\nConfiguration file: /a/b/c/../../site.cfg", "v\\nInstalledDir: /ok"]',
        '["clang", "v\\nInstalledDir: /a\\nInstalledDir: /b", "v\\nInstalledDir: /ok"]',
    ],
)
def test_incomplete_compiler_identity_cannot_prove_relocation(identity):
    from abicheck.comparability_profile import _clang_version_without_install_dir

    assert _clang_version_without_install_dir(identity) is None


@pytest.mark.parametrize(
    ("old_cfg", "new_cfg", "comparable"),
    [
        # icpx: config file beside the moved install tree.
        ("{d}/../icpx.cfg", "{d}/../icpx.cfg", True),
        ("{d}/icpx.cfg", "{d}/icpx.cfg", True),
        # Different install-relative config file: a different driver setup.
        ("{d}/../icpx.cfg", "{d}/../other.cfg", False),
        # Config file outside the install tree cannot be proven moved.
        ("/etc/icpx.cfg", "/etc/icpx.cfg", False),
        # Climbs out of both moved trees: the same spelling names unrelated
        # files, so the move is not proven.
        ("{d}/../../../site.cfg", "{d}/../../../site.cfg", False),
        ("{d}/../../site.cfg", "{d}/../../site.cfg", False),
        # Climbs out and back into a same-named directory: still outside.
        ("{d}/../../tree/site.cfg", "{d}/../../tree/site.cfg", False),
        ("{d}/../../installed/site.cfg", "{d}/../../installed/site.cfg", False),
        ("{d}/..", "{d}/..", False),
        ("{d}/sub/../../icpx.cfg", "{d}/sub/../../icpx.cfg", True),
    ],
)
def test_relocated_icpx_with_configuration_file(old_cfg, new_cfg, comparable):
    """A byte-identical icpx moved to another directory stays comparable."""
    import json

    def snapshot(install, cfg):
        installed = f"{install}/bin/compiler"
        banner = (
            "Intel(R) oneAPI DPC++/C++ Compiler 2026.1.0\n"
            "Target: x86_64-unknown-linux-gnu\nThread model: posix\n"
            f"InstalledDir: {installed}\n"
            f"Configuration file: {cfg.format(d=installed)}"
        )
        contract = compute_extraction_contract(
            l2_frontend_ran=True,
            compiler_family="clang",
            language_standard="c++",
            compiler_version=json.dumps(["clang", banner, banner]),
        )
        return AbiSnapshot(
            library="libfoo.so",
            version="1",
            contract=contract,
            ast_toolchain={"compiler_sha256": "a" * 64},
        )

    old = snapshot("/opt/intel/oneapi/compiler/2026.1", old_cfg)
    new = snapshot("/srv/sdk/compiler/2026.1", new_cfg)
    if comparable:
        check_contracts_comparable(old, new)
    else:
        with pytest.raises(ProfileMismatchError):
            check_contracts_comparable(old, new)
