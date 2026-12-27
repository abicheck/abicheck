"""Frozen extractor-generation corpus (bug class
``storage.cross_generation_spelling_drift``, plan H1 "Generalized testing").

``tests/fixtures/generations/gen<N>/corpus.json.gz`` is the corpus library
(``corpus/corpus.{h,cpp}``: undeduced ``auto`` returns, class templates with
defaults, typedefs and aliases, namespaces, scoped and unscoped enums,
fields, parameters, variables) dumped by the last main commit of extractor
generation N (``scripts/freeze_generation_corpus.py``; commits and tool
versions in ``manifest.json``). The frozen documents are kept exactly as
those builds wrote them -- none stamps ``fact_generations``, which is how a
real pre-stamp baseline arrives.

Oracles, none of which is the diff engine's own helper:

* **identical source, nothing to report** -- comparing a frozen dump with a
  fresh one of the same source has no ``breaking``/``api_break`` finding and
  carries a generation-drift notice;
* **every respelling is declared** -- the per-entity type spellings of a
  frozen dump and a fresh one differ only where applying the
  ``SPELLING_MIGRATIONS`` rewrites the frozen generation predates (applied
  here by a plain whole-word substitution, not the loader's migration code)
  turns the old spelling into the new one.
"""

from __future__ import annotations

import copy
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import API_BREAK_KINDS, BREAKING_KINDS
from abicheck.project_snapshot_legacy import (
    read_stored_snapshot_document,
    write_legacy_snapshot_package,
)
from abicheck.serialization import snapshot_from_dict
from abicheck.storage.extension_fact_catalog import (
    CXX_CONCEPT_HEADER_SCAN,
    EXPORT_READ,
)
from abicheck.storage.extension_facts import write_extension_fact
from abicheck.storage.generation_ledger import EXTRACTOR_GENERATION, RESOLVER_GENERATION
from abicheck.storage.generation_spelling_rows import SPELLING_MIGRATIONS
from abicheck.storage.reader_compatibility import GENERATION_DRIFT_NOTICE_MARKER
from abicheck.storage.snapshot_codec import SCHEMA_VERSION
from abicheck.storage.wire_extensions import WIRE_EXTENSIONS_KEY
from tests._abicheck_subprocess import abicheck_command

CORPUS_ROOT = Path(__file__).parent / "fixtures" / "generations"
#: The checkout under test. The subprocesses below run from a temp or fixture
#: directory, where ``python -m abicheck`` would otherwise import whatever
#: ``abicheck`` is installed, not this tree (so a generation bump would compare
#: the installed generation against itself).
_REPO_ROOT = Path(__file__).resolve().parents[1]
_ABICHECK_ENV = {
    **os.environ,
    "PYTHONPATH": str(_REPO_ROOT),
}
SOURCES = CORPUS_ROOT / "corpus"
MANIFEST: dict[str, Any] = json.loads(
    (CORPUS_ROOT / "manifest.json").read_text(encoding="utf-8")
)
FROZEN = sorted(int(g) for g in MANIFEST["entries"])
_GATING = {"BREAKING", "API_BREAK"}


def _frozen_document(generation: int) -> dict[str, Any]:
    path = CORPUS_ROOT / MANIFEST["entries"][str(generation)]["snapshot"]
    return json.loads(gzip.decompress(path.read_bytes()))


def _stamped_current(document: dict[str, Any]) -> dict[str, Any]:
    """*document* stamped with this build's generations, so the loader applies
    no migration and its stored spellings are read back verbatim.

    A deep copy, not a JSON round trip: a document read back from a stored
    package (``read_stored_snapshot_document``) carries its ADR-062 D14/D15
    carriers as a live ``WireExtensions`` under the private
    ``WIRE_EXTENSIONS_KEY`` -- the in-memory form ``snapshot_from_dict``
    consumes -- which JSON can neither encode nor must lose."""
    doc = copy.deepcopy(document)
    stamp = {
        "extractor": EXTRACTOR_GENERATION,
        "resolver": RESOLVER_GENERATION,
        "source": 0,
    }
    if "sections" in doc:
        doc["sections"]["provenance"]["payload"]["fact_generations"] = stamp
    else:
        doc["fact_generations"] = stamp
    return doc


def _spellings(document: dict[str, Any]) -> dict[tuple[str, str], str | None]:
    """Every stored type spelling, keyed by the entity and the position."""
    declarations = snapshot_from_dict(_stamped_current(document)).declarations
    out: dict[tuple[str, str], str | None] = {}
    for f in declarations.functions:
        key = f.mangled or f.name
        out[("return", key)] = f.return_type
        for index, param in enumerate(f.params):
            out[(f"param{index}", key)] = param.type
    for v in declarations.variables:
        out[("variable", v.mangled or v.name)] = v.type
    for t in declarations.types:
        out[("type", t.name)] = t.name
        for field in t.fields:
            out[("field", f"{t.name}.{field.name}")] = field.type
    for alias, target in declarations.typedefs.items():
        out[("typedef", alias)] = target
    for e in declarations.enums:
        out[("enum", e.name)] = e.name
    return out


def _declared_rewrite(spelling: str, generation: int) -> str:
    """*spelling* after every rewrite a generation above *generation*
    declares -- an independent whole-word substitution -- and, below
    generation 15, castxml's last-index array count read as an element count
    (the corpus is castxml-dumped; counts inside a template argument list are
    castxml's own, already correct, spelling)."""
    for introduced in sorted(SPELLING_MIGRATIONS):
        if introduced <= generation:
            continue
        for old, new in SPELLING_MIGRATIONS[introduced].rewrites:
            spelling = re.sub(rf"\b{re.escape(old)}\b", new, spelling)
    if generation < 15:
        head, sep, tail = spelling.rpartition(">")
        tail = re.sub(r"\[(\d+)\]", lambda m: f"[{int(m.group(1)) + 1}]", tail)
        spelling = head + sep + tail
    return spelling


def _declared_extent_shift(old: str, new: str, generation: int) -> bool:
    """Whether *old* -> *new* is the array-extent growth (``[N]`` ->
    ``[N + shift]``) a generation above *generation* declared."""
    shift = sum(
        change.extent_shift
        for introduced, change in SPELLING_MIGRATIONS.items()
        if introduced > generation
    )
    if not shift:
        return False
    old_parts, new_parts = re.split(r"\[(\d+)\]", old), re.split(r"\[(\d+)\]", new)
    if len(old_parts) != len(new_parts):
        return False
    return all(
        (a == b) if i % 2 == 0 else int(b) - int(a) in (0, shift)
        for i, (a, b) in enumerate(zip(old_parts, new_parts, strict=True))
    )


def _retired_between(function_name: str, generation: int, new_generation: int) -> bool:
    """Whether a generation in (*generation*, *new_generation*] declares it
    stopped recording functions named like this (an extractor artifact)."""
    return any(
        function_name.startswith(change.retires_function_prefixes)
        for introduced, change in SPELLING_MIGRATIONS.items()
        if generation < introduced <= new_generation
        and change.retires_function_prefixes
    )


def _undeclared_respellings(
    old: dict[str, Any],
    new: dict[str, Any],
    generation: int,
    new_generation: int = EXTRACTOR_GENERATION,
    *,
    reclassified_data: tuple[str, ...] = (),
    completed_specializations: tuple[str, ...] = (),
) -> list[str]:
    old_s, new_s = _spellings(old), _spellings(new)
    # A generation in between that declares it retired an extractor-artifact
    # function (castxml's compiler builtins at 57) drops it from the older
    # side before any spelling is compared; nothing else may.
    old_s = {
        key: spelling
        for key, spelling in old_s.items()
        if not _retired_between(key[1], generation, new_generation)
    }
    for name in reclassified_data:
        assert generation < 99 <= new_generation
        assert ("variable", name) not in old_s
        old_s[("variable", name)] = old_s.pop(("return", name))
    # Generation 150 records the specializations clang completes. The caller
    # names each one, so any other new entity still fails.
    for name in completed_specializations:
        assert generation < 150 <= new_generation
        assert ("type", name) in new_s and ("type", name) not in old_s
        new_s = {
            key: spelling
            for key, spelling in new_s.items()
            if key != ("type", name)
            and not (key[0] == "field" and key[1].startswith(f"{name}."))
        }
    assert set(old_s) == set(new_s), "the entity sets must match first"
    return [
        f"{key}: {old_s[key]!r} -> {new_s[key]!r}"
        for key in sorted(old_s, key=str)
        if old_s[key] != new_s[key]
        and (
            old_s[key] is None
            or (
                _declared_rewrite(old_s[key], generation) != new_s[key]
                and not _declared_extent_shift(
                    _declared_rewrite(old_s[key], generation), new_s[key], generation
                )
            )
        )
    ]


def _gating(result: Any) -> list[str]:
    """Findings whose effective verdict is ``breaking`` or ``api_break``."""
    gating_kinds = BREAKING_KINDS | API_BREAK_KINDS
    return [
        f"{c.kind.value}: {c.symbol}"
        for c in result.changes
        if (
            c.effective_verdict.value in _GATING
            if c.effective_verdict is not None
            else c.kind in gating_kinds
        )
    ] + (
        []
        if result.verdict.value not in _GATING
        else [f"verdict {result.verdict.value}"]
    )


# ── corpus bookkeeping (fast) ────────────────────────────────────────────────


def test_frozen_snapshots_match_the_committed_sources() -> None:
    """A frozen dump is only evidence for the sources it was dumped from;
    editing ``corpus/`` must come with a refreeze."""
    digest = hashlib.sha256()
    for path in sorted(SOURCES.iterdir()):
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    assert digest.hexdigest() == MANIFEST["sources_sha256"]


def test_every_retired_generation_is_frozen_or_explained() -> None:
    covered = set(FROZEN) | {int(g) for g in MANIFEST["skipped"]}
    assert covered == set(range(1, EXTRACTOR_GENERATION))
    for reason in MANIFEST["skipped"].values():
        assert len(reason.split()) >= 5, reason
    for generation in FROZEN:
        assert (CORPUS_ROOT / f"gen{generation}" / "corpus.json.gz").is_file()


def test_corpus_exercises_the_spelling_that_drifted() -> None:
    """The corpus must contain the shape the field report escaped through,
    or the oracles below would pass vacuously for generations below 6."""
    old = _spellings(_frozen_document(min(FROZEN)))
    assert "AutoType&" in old.values()
    assert any("<" in s for s in old.values() if s)  # template spellings
    assert any(k[0] == "typedef" for k in old)
    assert any(k[0] == "enum" for k in old)


_CARRIED_FACTS: list[tuple[str, list[tuple[Any, Any]]]] = [
    ("none", []),
    ("export_read complete", [(EXPORT_READ, {})]),
    ("export_read partial", [(EXPORT_READ, {"elf": "partial"})]),
    ("concept scan", [(CXX_CONCEPT_HEADER_SCAN, False)]),
    (
        "both, as a fresh dump writes them",
        [(EXPORT_READ, {}), (CXX_CONCEPT_HEADER_SCAN, False)],
    ),
]


#: The oldest, a middle and the newest frozen generation: the shapes that
#: predate the carriers, and the ones that already record them.
_CARRIER_GENERATIONS = sorted({FROZEN[0], FROZEN[len(FROZEN) // 2], FROZEN[-1]})


@pytest.mark.parametrize("generation", _CARRIER_GENERATIONS)
@pytest.mark.parametrize(
    "facts", [f for _, f in _CARRIED_FACTS], ids=[i for i, _ in _CARRIED_FACTS]
)
def test_spellings_read_a_stored_package_document_with_its_carriers(
    generation: int, facts: list[tuple[Any, Any]], tmp_path: Path
) -> None:
    """The respelling oracle reads a document as the stored-package path
    returns it -- extension facts carried as a live ``WireExtensions`` under
    ``WIRE_EXTENSIONS_KEY`` -- exactly as it reads the plain frozen document
    (its oracle here), and leaves the carriers in place. A JSON round trip
    raised on them, which reddened ``package/1``'s fresh-production test once
    every dump began recording ``abicheck.export_read`` (#1914)."""
    frozen = _frozen_document(generation)
    snap = snapshot_from_dict(_stamped_current(frozen))
    for fact, value in facts:
        write_extension_fact(snap, fact, value)
        if fact is CXX_CONCEPT_HEADER_SCAN:  # a writer takes it from the model
            snap.cxx_concept_header_scan = value
    root = tmp_path / "pkg"
    write_legacy_snapshot_package(
        snap, root, artifact_id="a", max_known_schema_version=SCHEMA_VERSION
    )
    stored, _ = read_stored_snapshot_document(root)
    if facts:
        assert WIRE_EXTENSIONS_KEY in stored
    assert _spellings(stored) == _spellings(frozen)
    stamped = _stamped_current(stored)
    assert stamped.get(WIRE_EXTENSIONS_KEY) == stored.get(WIRE_EXTENSIONS_KEY)
    if WIRE_EXTENSIONS_KEY in stored:
        # A copy: stamping and decoding it never touches the caller's document.
        assert stamped[WIRE_EXTENSIONS_KEY] is not stored[WIRE_EXTENSIONS_KEY]


@pytest.mark.parametrize("generation", FROZEN)
def test_frozen_dump_compares_clean_against_newest_frozen(generation: int) -> None:
    """Fast stand-in for the fresh-dump oracle below: every frozen generation
    against the newest frozen one, both read as real pre-stamp baselines."""
    newest = max(g for g in FROZEN if _frozen_profile(g) == _frozen_profile(generation))
    old = snapshot_from_dict(_frozen_document(generation))
    new = snapshot_from_dict(_frozen_document(newest))
    result = compare(old, new)
    assert _gating(result) == []
    assert (
        _undeclared_respellings(
            _frozen_document(generation),
            _frozen_document(newest),
            generation,
            newest,
        )
        == []
    )


# ── against a fresh dump (integration: g++ + castxml) ────────────────────────


def _tool_banner(tool: str) -> str:
    """First line of ``tool --version`` (castxml prints it on stderr)."""
    proc = subprocess.run([tool, "--version"], capture_output=True, text=True)
    lines = (proc.stdout + proc.stderr).strip().splitlines()
    return lines[0].strip() if lines else ""


def _profile(generation: int) -> tuple[str, str]:
    row = MANIFEST["entries"][str(generation)]
    return row["compiler"], row["castxml"]


def _compiler_identity(document: dict[str, Any]) -> str:
    # The extraction contract includes the bundled Clang version and target.
    return document["sections"]["layout"]["payload"]["contract"]["profile_fields"][
        "compiler_version"
    ]


@cache
def _frozen_profile(generation: int) -> tuple[str, str, str]:
    return (*_profile(generation), _compiler_identity(_frozen_document(generation)))


def _host_generations(fresh: Path | None = None) -> list[int]:
    host = (_tool_banner("g++"), _tool_banner("castxml"))
    if fresh is None:
        return [g for g in FROZEN if _profile(g) == host]
    actual = (*host, _compiler_identity(json.loads(fresh.read_text(encoding="utf-8"))))
    return [g for g in FROZEN if _frozen_profile(g) == actual]


@pytest.fixture(scope="module")
def fresh_dump(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if shutil.which("g++") is None or shutil.which("castxml") is None:
        pytest.skip("needs g++ and castxml")
    if not _host_generations():
        pytest.skip("no frozen generation matches this compiler and CastXML")
    work = tmp_path_factory.mktemp("generation_corpus")
    lib = work / "libcorpus.so"
    cmd = [
        "g++",
        "-std=c++17",
        "-shared",
        "-fPIC",
        "-O0",
        "-o",
        str(lib),
        str(SOURCES / "corpus.cpp"),
    ]
    built = subprocess.run(cmd, capture_output=True, text=True)
    if built.returncode != 0:
        pytest.fail(f"{' '.join(cmd)} failed:\n{built.stderr}")
    out = work / "fresh.json"
    dumped = subprocess.run(
        abicheck_command(
            "dump",
            str(lib),
            "-H",
            str(SOURCES / "corpus.h"),
            "--label",
            "1",
            "-o",
            str(out),
        ),
        capture_output=True,
        text=True,
        cwd=work,
        env=_ABICHECK_ENV,
    )
    if dumped.returncode != 0:
        pytest.fail(f"abicheck dump failed:\n{dumped.stderr}")
    if not _host_generations(out):
        pytest.skip("no frozen generation matches the complete compiler identity")
    return out


@pytest.mark.integration
@pytest.mark.parametrize("generation", FROZEN)
def test_frozen_generation_compares_clean_against_fresh_dump(
    generation: int, fresh_dump: Path
) -> None:
    if generation not in _host_generations(fresh_dump):
        pytest.skip("different frozen toolchain")
    old = snapshot_from_dict(_frozen_document(generation))
    new = snapshot_from_dict(json.loads(fresh_dump.read_text(encoding="utf-8")))
    result = compare(old, new)
    assert _gating(result) == []
    assert any(GENERATION_DRIFT_NOTICE_MARKER in w for w in result.coverage_warnings)


@pytest.mark.integration
@pytest.mark.parametrize("generation", FROZEN)
def test_every_respelling_against_fresh_dump_is_a_declared_migration(
    generation: int, fresh_dump: Path
) -> None:
    """The detector for the next ``AutoType``: a fresh dump that spells any
    entity differently from an older generation, without a
    ``SPELLING_MIGRATIONS`` rule mapping one to the other, fails here."""
    if generation not in _host_generations(fresh_dump):
        pytest.skip("different frozen toolchain")
    fresh = json.loads(fresh_dump.read_text(encoding="utf-8"))
    assert (
        _undeclared_respellings(
            _frozen_document(generation), fresh, generation, EXTRACTOR_GENERATION
        )
        == []
    )


@pytest.mark.integration
def test_require_same_generation_refuses_a_frozen_baseline(fresh_dump: Path) -> None:
    baseline = (
        CORPUS_ROOT
        / MANIFEST["entries"][str(max(_host_generations(fresh_dump)))]["snapshot"]
    )
    refused = subprocess.run(
        abicheck_command(
            "compare",
            str(baseline),
            str(fresh_dump),
            "--require-same-generation",
        ),
        capture_output=True,
        text=True,
        env=_ABICHECK_ENV,
    )
    assert refused.returncode == 64, refused.stderr
    assert "re-dump baseline" in refused.stderr
    same = subprocess.run(
        abicheck_command(
            "compare",
            str(fresh_dump),
            str(fresh_dump),
            "--require-same-generation",
        ),
        capture_output=True,
        text=True,
        env=_ABICHECK_ENV,
    )
    assert same.returncode == 0, same.stderr
