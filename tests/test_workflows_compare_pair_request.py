"""``build_pair_session_request`` states a single-pair compare without Click.

The request the session runs on is assembled by the workflows owner from
already-parsed values. These tests call it directly -- no Click context, no
command line -- and pin the normalisation it owns (absent optionals become
empty collections, the config and debug values are carried through).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from abicheck.workflows.compare.pair_request import build_pair_session_request
from abicheck.workflows.compare.session_request import PairSessionRequest
from abicheck.workflows.dump.project_config import DumpDebugConfig


def _build(**overrides: object) -> PairSessionRequest:
    kwargs: dict[str, object] = dict(
        old_input=Path("old.so"),
        new_input=Path("new.so"),
        old_version="1.0",
        new_version="2.0",
        headers=(Path("api.h"),),
        old_headers_only=(),
        new_headers_only=(),
        includes=(),
        old_includes_only=(),
        new_includes_only=(),
        exclude_headers=None,
        include_labels=None,
        old_manifest_obj=None,
        new_manifest_obj=None,
        lang="c++",
        lang_explicit=False,
        header_backend="auto",
        old_header_backend=None,
        new_header_backend=None,
        sysroot=None,
        nostdinc=False,
        gcc_options=None,
        compiler_path=None,
        compiler_prefix=None,
        compiler_option_tokens=(),
        defines=(),
        frontend_context="host",
        config_overrides=None,
        debug=DumpDebugConfig(),
        old_debug_roots=[],
        new_debug_roots=[],
        depth=None,
        old_sources=None,
        new_sources=None,
        old_build_info=None,
        new_build_info=None,
        probe_matrix_old=None,
        probe_matrix_new=None,
        since=None,
        changed_paths=(),
        abi3=None,
        old_devel_package=None,
        new_devel_package=None,
        follow_deps=False,
        search_paths=(),
        ld_library_path="",
        include_dependencies=False,
        policy="strict_abi",
        policy_file_path=None,
        suppress=None,
        severity_preset=None,
        pack_paths=(),
        policy_selected_by=None,
        policy_selected_path=None,
        policy_selected_sha=None,
        contract_mode=None,
        contract_evaluation=True,
        acknowledgments=None,
        diagnostic_comparison=False,
        require_same_generation=False,
        config=None,
        cfg_path=None,
        project_cfg=None,
        resolved_cfg=SimpleNamespace(),
        cfg_sha=None,
        stated_options=frozenset(),
    )
    kwargs.update(overrides)
    return build_pair_session_request(**kwargs)  # type: ignore[arg-type]


def test_operands_and_versions_are_carried_through() -> None:
    request = _build()
    assert request.operands.old == Path("old.so")
    assert request.operands.new == Path("new.so")
    assert request.operands.old_version == "1.0"
    assert request.operands.new_version == "2.0"


def test_absent_optional_collections_normalise_to_empty() -> None:
    request = _build(exclude_headers=None, config_overrides=None)
    assert request.headers.exclude_headers == ()
    assert request.compile.config_overrides == {}


def test_exclude_headers_and_debug_roots_become_tuples() -> None:
    request = _build(
        exclude_headers=["*/internal/*"],
        old_debug_roots=[Path("/usr/lib/debug")],
        new_debug_roots=[],
    )
    assert request.headers.exclude_headers == ("*/internal/*",)
    assert request.evidence.old_debug_roots == (Path("/usr/lib/debug"),)
    assert request.evidence.new_debug_roots == ()


def test_debug_config_is_carried_through_unchanged() -> None:
    debug = DumpDebugConfig(format="dwarf", dwarf_only=True, pdb_path=Path("a.pdb"))
    request = _build(debug=debug)
    assert request.evidence.debug is debug


def test_policy_and_same_generation_flags_pass_through() -> None:
    request = _build(
        policy="sdk",
        contract_evaluation=False,
        require_same_generation=True,
        policy_selected_by="--policy",
    )
    assert request.policy.policy == "sdk"
    assert request.policy.contract_evaluation is False
    assert request.policy.require_same_generation is True
    assert request.policy.policy_selected_by == "--policy"


def test_project_context_derives_config_explicit_from_config() -> None:
    explicit = _build(config=Path("cfg.yml"), cfg_path=Path("cfg.yml"))
    discovered = _build(config=None, cfg_path=Path("/repo/.abicheck.yml"))
    assert explicit.project.config_explicit is True
    assert discovered.project.config_explicit is False
    assert discovered.project.path == Path("/repo/.abicheck.yml")


def test_stated_options_are_kept_as_given() -> None:
    request = _build(stated_options=frozenset({"policy", "lang"}))
    assert request.stated_options == frozenset({"policy", "lang"})
