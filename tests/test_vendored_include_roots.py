"""Package-shipped include roots: versioned vendored-root inference and the
``include_sequence`` comparability carve-out for one-sided package roots.

Bug class: a release that gains, drops or re-versions a vendored dependency
(``include/eve-2023.2.15/``) was refused as incomparable (exit 16), and the
vendored root was not inferred, so integrators scripted both by hand.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from abicheck.comparability_sequences import (
    include_sequence_is_scope_confirmed_evolution,
)
from abicheck.compare.package_include_slots import (
    drop_one_sided_package_slots,
    is_package_slot_payload,
    package_slot_token,
)
from abicheck.extract.vendored_include_roots import vendored_child_roots
from abicheck.header_utils import _implicit_header_includes
from abicheck.model.vendored_include_roots import vendored_root_name


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("eve-2023.2.15", "eve"),
        ("fmt-10.1.0", "fmt"),
        ("tbb-2021.11", "tbb"),
        ("my-lib-1.0", "my-lib"),
        ("boost-1_84_0", "boost"),
        ("eve", "eve"),  # unversioned: the directory name itself
        ("eve-latest", "eve-latest"),  # suffix does not start with a digit
    ],
)
def test_vendored_root_name(name: str, expected: str) -> None:
    assert vendored_root_name(Path("/x") / name) == expected


def _tree(root: Path, files: list[str]) -> None:
    for rel in files:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("// h\n")


def test_vendored_child_roots_only_versioned_namespaced(tmp_path: Path) -> None:
    inc = tmp_path / "include"
    _tree(
        inc,
        [
            "svs/c_api.h",  # owned headers, unversioned: not a vendored root
            "eve-2023.2.15/eve/eve.hpp",  # versioned, namespaced: vendored
            "fmt-10.1.0/fmt/core.h",  # versioned, namespaced: vendored
            "flat-1.0/flat.h",  # versioned but flat (file directly inside)
            "empty-2.0/.keep_dir/x.h",
        ],
    )
    (inc / "empty-2.0" / ".keep_dir").rename(inc / "empty-2.0" / "keep")
    got = [p.name for p in vendored_child_roots(inc)]
    assert got == ["empty-2.0", "eve-2023.2.15", "fmt-10.1.0"]


def test_vendored_child_roots_missing_dir(tmp_path: Path) -> None:
    assert vendored_child_roots(tmp_path / "nope") == []


def test_implicit_includes_add_vendored_root(tmp_path: Path) -> None:
    prefix = tmp_path / "prefix"
    _tree(prefix / "include", ["svs/c_api.h", "eve-2023.2.15/eve/eve.hpp"])
    dirs = _implicit_header_includes([prefix / "include" / "svs" / "c_api.h"])
    resolved = {Path(d).resolve() for d in dirs}
    assert (prefix / "include" / "eve-2023.2.15").resolve() in resolved


@pytest.mark.parametrize(
    ("payload", "ok"),
    [("eve", True), ("my-lib", True), ("", False), ("a/b", False), ("a:b", False)],
)
def test_package_slot_payload(payload: str, ok: bool) -> None:
    assert is_package_slot_payload(payload) is ok


def test_package_slot_token_only_strictly_inside_owned(tmp_path: Path) -> None:
    owned = tmp_path / "include"
    assert package_slot_token(owned / "eve-1.0", [owned]) == "pkg:eve"
    assert package_slot_token(owned, [owned]) is None
    assert package_slot_token(tmp_path / "elsewhere" / "eve-1.0", [owned]) is None


H = "hdrs:<single-header>"


def _seq(*slots: str) -> str:
    return json.dumps([f"{i}:{s}" for i, s in enumerate(slots)])


@pytest.mark.parametrize(
    ("old", "new", "ok"),
    [
        # gaining / losing a vendored dependency is evolution
        (_seq(H), _seq(H, "pkg:eve"), True),
        (_seq(H, "pkg:eve"), _seq(H), True),
        (_seq(H, "pkg:eve"), _seq(H, "pkg:fmt"), True),
        # a version bump keeps the name: identical tokens
        (_seq(H, "pkg:eve"), _seq(H, "pkg:eve"), True),
        # environment roots still refuse
        (_seq(H), _seq(H, "ext:sha256:" + "a" * 64), False),
        # a valid, unchanged external root beside a one-sided vendored root
        (
            _seq(H, "ext:sha256:" + "a" * 64),
            _seq(H, "ext:sha256:" + "a" * 64, "pkg:eve"),
            True,
        ),
        (_seq(H, "ext:sha256:" + "1" * 64), _seq(H, "ext:sha256:" + "2" * 64), False),
        # malformed package slot refuses
        (_seq(H), _seq(H, "pkg:a/b"), False),
        (_seq(H), _seq(H, "pkg:"), False),
    ],
)
def test_include_sequence_package_slot_carve_out(old: str, new: str, ok: bool) -> None:
    assert include_sequence_is_scope_confirmed_evolution(old, new, None) is ok


def test_drop_one_sided_package_slots_keeps_shared_multiplicity() -> None:
    old = [H, "pkg:eve", "pkg:eve", "ext:sha256:" + "1" * 64]
    new = [H, "pkg:eve", "ext:sha256:" + "1" * 64, "pkg:fmt"]
    assert drop_one_sided_package_slots(old, new) == (
        [H, "pkg:eve", "ext:sha256:" + "1" * 64],
        [H, "pkg:eve", "ext:sha256:" + "1" * 64],
    )


@pytest.mark.parametrize(
    ("rel", "expected"),
    [
        ("include/eve-1.0/eve/wide.h", "UNKNOWN"),  # vendored: compile context
        ("include/svs/api.h", "PUBLIC_HEADER"),
        ("include/svs/detail/impl.h", "PUBLIC_HEADER"),
        ("src/private.h", "PRIVATE_HEADER"),  # still the library's own
    ],
)
def test_vendored_declarations_are_not_private(
    tmp_path: Path, rel: str, expected: str
) -> None:
    from abicheck.extract.declaration_provenance import (
        build_public_set,
        classify_origin,
        split_include_roots,
    )
    from abicheck.extract.vendored_include_roots import with_vendored_roots

    _tree(tmp_path, ["include/svs/api.h", "include/eve-1.0/eve/wide.h"])
    public_dirs = [tmp_path / "include" / "svs"]
    header_segs, dir_segs, have = build_public_set([], public_dirs)
    dir_segs, compile_only = split_include_roots(
        header_segs, dir_segs, with_vendored_roots(None, [], public_dirs)
    )
    origin = classify_origin(
        str((tmp_path / rel).resolve()),
        header_segs,
        dir_segs,
        have_public_set=have,
        compile_only_dir_segs=compile_only,
    )
    assert origin.name == expected


def test_with_vendored_roots_keeps_explicit_dirs_first(tmp_path: Path) -> None:
    from abicheck.extract.vendored_include_roots import with_vendored_roots

    _tree(tmp_path, ["include/svs/api.h", "include/eve-1.0/eve/wide.h"])
    vendored = (tmp_path / "include" / "eve-1.0").resolve()
    explicit = [tmp_path / "extra"]
    assert with_vendored_roots(explicit, [tmp_path / "include" / "svs"]) == [
        *explicit,
        vendored,
    ]
    # an explicit -I of the same root is not repeated
    assert with_vendored_roots([vendored], [tmp_path / "include" / "svs"]) == [vendored]


class TestDropOneSidedPackageSlotsContract:
    """``drop_one_sided_package_slots`` stated as invariants over every
    sequence of up to three tokens from a small alphabet (exhaustive)."""

    ALPHABET = ("pkg:eve", "pkg:fmt", "ext:sha256:" + "a" * 64, "hdrs:<single-header>")

    @classmethod
    def _sequences(cls) -> list[tuple[str, ...]]:
        from itertools import product

        return [seq for n in range(4) for seq in product(cls.ALPHABET, repeat=n)]

    @staticmethod
    def _non_pkg(seq: list[str] | tuple[str, ...]) -> list[str]:
        return [t for t in seq if not t.startswith("pkg:")]

    @staticmethod
    def _oracle_pkg_count(old: tuple[str, ...], new: tuple[str, ...], t: str) -> int:
        return min(old.count(t), new.count(t))

    def test_invariants(self) -> None:
        seqs = self._sequences()
        for old in seqs:
            for new in seqs:
                kept_old, kept_new = drop_one_sided_package_slots(old, new)
                # non-package tokens survive untouched, in order
                assert self._non_pkg(kept_old) == self._non_pkg(old)
                assert self._non_pkg(kept_new) == self._non_pkg(new)
                # each package token survives exactly min(old, new) times
                for t in ("pkg:eve", "pkg:fmt"):
                    want = self._oracle_pkg_count(old, new, t)
                    assert kept_old.count(t) == want
                    assert kept_new.count(t) == want
                # kept tokens are a subsequence of the input
                it = iter(old)
                assert all(any(x == y for y in it) for x in kept_old)
                # symmetry and idempotence
                assert drop_one_sided_package_slots(new, old) == (kept_new, kept_old)
                assert drop_one_sided_package_slots(kept_old, kept_new) == (
                    kept_old,
                    kept_new,
                )


def test_unsupported_package_name_keeps_the_external_token(tmp_path: Path) -> None:
    owned = tmp_path / "include"
    assert package_slot_token(owned / "vendor:compat", [owned]) is None


def test_with_vendored_roots_follows_the_lexical_include_ancestor(
    tmp_path: Path,
) -> None:
    from abicheck.extract.vendored_include_roots import with_vendored_roots

    # pkg/include/svs is a symlink to elsewhere/svs: resolving it alone loses
    # the lexical pkg/include ancestor that holds the vendored root.
    _tree(tmp_path, ["elsewhere/svs/api.h", "pkg/include/eve-1.0/eve/wide.h"])
    (tmp_path / "pkg" / "include" / "svs").symlink_to(tmp_path / "elsewhere" / "svs")
    got = with_vendored_roots(None, [tmp_path / "pkg" / "include" / "svs"])
    assert [p.name for p in got] == ["eve-1.0"]


def test_vendored_child_roots_skip_an_unlistable_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import abicheck.extract.vendored_include_roots as mod

    _tree(tmp_path, ["eve-1.0/eve/a.h", "fmt-2.0/fmt/b.h"])
    real = mod._is_namespaced

    def flaky(directory: Path) -> bool:
        if directory.name == "eve-1.0":
            raise PermissionError(directory)
        return real(directory)

    monkeypatch.setattr(mod, "_is_namespaced", flaky)
    assert [p.name for p in vendored_child_roots(tmp_path)] == ["fmt-2.0"]
