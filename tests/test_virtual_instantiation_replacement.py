# SPDX-License-Identifier: Apache-2.0
"""A changed virtual in an instantiated class versus a genuine lost export."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.compare import template_instance_absence as absence
from abicheck.dumper import dump
from abicheck.elf_metadata import ElfMetadata, ElfSymbol
from abicheck.model import AbiSnapshot, Fact, Function
from abicheck.model.elf_facts import SymbolBinding, SymbolType

_NAME = "_ZN5PanelIiE4readE"
_OLD = _NAME + "y"
_NEW = _NAME + "o"
_OVERLOAD = _NAME + "d"
_STEM = "decl://Panel::read#sha256:"


def _snap(
    version: str,
    symbols: tuple[str, ...],
    digest: str | None,
    *,
    exported: tuple[str, ...] | None = None,
    declared: bool = True,
) -> AbiSnapshot:
    exports = symbols if exported is None else exported
    return AbiSnapshot(
        library="lib.so",
        version=version,
        from_headers=True,
        header_declaration_ids=frozenset({_STEM + digest * 64}) if digest else None,
        functions=[
            Function(
                name="read",
                mangled=symbol,
                return_type="int",
                is_virtual=True,
                declared_in_headers_fact=Fact.present(True)
                if declared
                else Fact.not_collected(),
                binary_exported_fact=Fact.present(symbol in exports),
                elf_binding=SymbolBinding.WEAK,
            )
            for symbol in symbols
        ],
        elf=ElfMetadata(
            machine="x86-64",
            symbols=[
                ElfSymbol(
                    name=name, binding=SymbolBinding.WEAK, sym_type=SymbolType.FUNC
                )
                for name in (*exports, "anchor")
            ],
        ),
    )


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (_snap("1", (_OLD,), "a"), _snap("2", (), "a")),
        (_snap("1", (_OLD,), None), _snap("2", (_NEW,), "b")),
        (_snap("1", (_OLD,), "a"), _snap("2", (_NEW,), "a")),
        (_snap("1", (_OLD,), "a"), _snap("2", (_NEW,), "b", declared=False)),
        (_snap("1", (_OLD,), "a"), _snap("2", (_NEW,), "b", exported=())),
        (_snap("1", (_OLD, _OVERLOAD), "a"), _snap("2", (_NEW,), "b")),
        (_snap("1", (_OLD,), "a"), _snap("2", (_NEW, _OVERLOAD), "b")),
        (_snap("1", (_OLD,), "a"), _snap("2", ("_ZN5PanelIlE4readEo",), "b")),
    ],
    ids=[
        "lost",
        "unknown-primary",
        "same-primary",
        "unknown-declaration",
        "not-exported",
        "old-overload",
        "new-overload",
        "other-specialization",
    ],
)
def test_no_signature_pair_without_a_unique_declared_replacement(
    old: AbiSnapshot, new: AbiSnapshot
) -> None:
    rule = absence.TemplateInstanceAbsence(new, old)
    found = rule.changes_for(_OLD, old.function_map[_OLD], False)
    assert found is not None
    assert [(c.kind, c.symbol) for c in found] == [
        (ChangeKind.FUNC_VISIBILITY_CHANGED, _OLD)
    ]


def test_only_scan_for_replacements_once_and_only_on_a_loss(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = _snap("1", (_OLD,), "a")
    new = _snap("2", (_NEW,), "b")
    kept = _snap("2", (_NEW,), "b", exported=(_OLD, _NEW))
    calls = []
    original = absence.uniquely_replaced_keys

    def indexed(a: AbiSnapshot, b: AbiSnapshot) -> set[str]:
        calls.append((a, b))
        return original(a, b)

    monkeypatch.setattr(absence, "uniquely_replaced_keys", indexed)
    retained = absence.TemplateInstanceAbsence(kept, old)
    assert retained.changes_for(_OLD, old.function_map[_OLD], False) == []
    assert not calls
    rule = absence.TemplateInstanceAbsence(new, old)
    for _ in range(3):
        assert rule.changes_for(_OLD, old.function_map[_OLD], False) is None
    assert calls == [(old, new)]


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not all(shutil.which(t) for t in ("g++", "castxml", "clang++")),
    reason="Linux x86-64 Itanium C++ ABI and CastXML with Clang",
)
def test_parameter_change_and_hidden_export_on_stripped_dsos(tmp_path: Path) -> None:
    def build(version: str, ty: str, hidden: bool = False) -> AbiSnapshot:
        root = tmp_path / version
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(
            f"template<class T> struct Panel {{ virtual int read({ty}); }};\n"
            "extern template struct Panel<int>;\n"
            "Panel<int> *get();\n"
        )
        so = root / "lib.so"
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-shared",
                "-O2",
                "-fPIC",
                "-s",
                *(["-fvisibility=hidden"] if hidden else []),
                "-x",
                "c++",
                "-",
                "-o",
                str(so),
            ],
            input='#include "api.hpp"\n'
            f"template<class T> int Panel<T>::read({ty} a) {{ return a == 1; }}\n"
            "template struct Panel<int>;\n"
            '__attribute__((visibility("default"))) Panel<int> *get() { static Panel<int> p; return &p; }\n',
            cwd=root,
            text=True,
            check=True,
        )
        return dump(
            so,
            [header],
            version=version,
            public_headers=[header],
            lang="c++",
            gcc_options="-std=c++17",
            header_backend="castxml",
        )

    old = build("1", "unsigned long long")
    changed = compare(old, build("2", "unsigned __int128"))
    assert changed.verdict == Verdict.BREAKING
    assert [
        (c.kind, c.old_value, c.new_value)
        for c in changed.changes
        if c.symbol in {_OLD, _NEW}
    ] == [(ChangeKind.FUNC_PARAMS_CHANGED, _OLD, _NEW)]
    hidden = compare(old, build("3", "unsigned long long", hidden=True))
    assert hidden.verdict == Verdict.BREAKING
    assert [c.kind for c in hidden.changes if c.symbol == _OLD] == [
        ChangeKind.FUNC_VISIBILITY_CHANGED
    ]
