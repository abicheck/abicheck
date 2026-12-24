# Copyright 2026 Nikolay Petrov
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Flow-2 build-emitted facts artifact protocol (ADR-035 D5, G19.4).

The product build drops a self-describing ``abicheck_inputs/`` directory next to
its binary; abicheck then **ingests** the normalized facts without re-running a
compiler frontend (Flow 2). This is the closed-source / vendor path: the build
already paid the parse cost, so abicheck just folds the emitted facts into a
:class:`~abicheck.buildsource.pack.BuildSourcePack` and rides the existing
``merge`` flow (artifact-side dump + source-side facts → one baseline).

Layout::

    abicheck_inputs/
      manifest.json              # kind: abicheck_inputs, library/version, paths
      binary/…                   # the shipped artifact (dumped separately, L0-L2)
      headers/…                  # public headers (dumped separately, L2)
      build/compile_commands.json  # optional → L3 build evidence
      source_facts/*.jsonl       # PREFERRED — normalized SourceAbiTu, one per line → L4/L5
      raw_ast/*.json.zst         # optional, debug/forensic only — never ingested
      pp/*.macros.jsonl  deps/*.d  # optional preprocessor/dep provenance

**Canonical rule (ADR-035 D5):** normalized ``source_facts/*.jsonl`` are the
comparison format. ``raw_ast/`` is an MVP-ingest / forensic fallback only and is
*not* read here — a build that can only emit raw AST should normalize it into
``source_facts`` before dropping the pack.

Ingestion is **pure parsing**: it reads JSON, never runs a tool, so it is safe in
CI with no compiler (mirrors the ADR-028 D6 non-executing adapter discipline).
The binary/header L0-L2 dump stays the artifact side's job (normal ``dump``); this
module produces the source-side L3/L4/L5 pack that ``merge`` folds against it.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import zlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .adapters.compile_db import CompileDbAdapter
from .build_evidence import BuildEvidence
from .inline import build_inline_coverage
from .model import BuildSourceManifest, ExtractorRecord
from .pack import BuildSourcePack
from .source_abi import SourceAbiTu
from .source_link import link_source_abi

#: Manifest ``kind`` discriminator — distinguishes a Flow-2 inputs pack from an
#: on-disk :class:`BuildSourcePack` (whose manifest carries
#: ``build_source_pack_version`` and no ``kind``).
INPUTS_KIND = "abicheck_inputs"

#: Protocol version, independent of every other schema version (ADR-028 D8).
ABICHECK_INPUTS_VERSION = 1

INPUTS_MANIFEST_NAME = "manifest.json"
#: Default location of the L3 compile DB inside the pack.
DEFAULT_COMPILE_DB_REL = "build/compile_commands.json"
#: Default sub-directory of normalized per-TU source facts.
SOURCE_FACTS_DIR = "source_facts"


def _opt_str(raw: Any, default: str = "") -> str:
    """Coerce an optional manifest string, treating JSON ``null`` as the default.

    A producer that serializes an unset optional field as ``null`` would
    otherwise become the literal ``"None"`` via ``str(None)`` — and for a path
    field like ``compile_db`` that silently points at a nonexistent file and
    drops the layer (Codex review). ``None`` → *default*; anything else →
    ``str(raw)``.
    """
    return default if raw is None else str(raw)


def _safe_pack_path(root: Path, entry: str, diagnostics: list[str]) -> Path | None:
    """Resolve a manifest-relative path, refusing absolute or escaping entries.

    Protocol paths are documented as **pack-relative** (ADR-035 D5). An absolute
    path, a ``..`` that climbs out of the pack, or a symlink that resolves
    outside it could read arbitrary runner files into the L4/L5 baseline, so it
    is refused with a diagnostic rather than followed (Codex review). The check
    is on the *resolved* path, so symlink escapes are caught too. Returns the
    joined (unresolved, for a stable user-facing path) path when safe, else
    ``None``.
    """
    if Path(entry).is_absolute():
        diagnostics.append(f"refused absolute path outside pack: {entry}")
        return None
    root_resolved = root.resolve()
    candidate = (root / entry).resolve()
    if candidate != root_resolved and not candidate.is_relative_to(root_resolved):
        diagnostics.append(f"refused path escaping pack root: {entry}")
        return None
    return root / entry


@dataclass
class InputsManifest:
    """Declarative manifest for an ``abicheck_inputs/`` pack (Flow 2).

    Every field is optional/defaulted so a hand-written or older-protocol
    manifest never aborts a load (the forward-compat convention used across
    ``buildsource``). Relative paths are resolved against the pack root.
    """

    kind: str = INPUTS_KIND
    abicheck_inputs_version: int = ABICHECK_INPUTS_VERSION
    library: str = ""
    version: str = ""
    #: Free-text producer id, e.g. "abicheck-clang-plugin 0.3" or "abicheck-cc".
    created_by: str = ""
    created_at: str = ""
    #: Relative path to the shipped artifact (informational; dumped separately).
    binary: str = ""
    #: Relative paths to public headers (informational; dumped separately).
    headers: list[str] = field(default_factory=list)
    #: Relative path to the L3 compile DB; "" → auto-detect DEFAULT_COMPILE_DB_REL.
    compile_db: str = ""
    #: Relative paths/dirs of normalized source-fact files; "" → SOURCE_FACTS_DIR.
    source_facts: list[str] = field(default_factory=list)
    #: Exported (mangled) symbols the build already knows, if any. When empty the
    #: surface is relinked against the artifact side's exports during ``merge``.
    exported_symbols: list[str] = field(default_factory=list)
    #: Pack-level canonical fact-set identity (ADR-038 C.8), when the producer
    #: declares one at the manifest level (the Clang plugin does; a producer
    #: that only stamps per-TU records leaves this ``{}`` and
    #: ``inputs validate`` falls back to the TU records).
    fact_set: dict[str, Any] = field(default_factory=dict)
    #: Pack-relative path to the most recent ``inputs compact`` output, if any
    #: ("" before the first compaction). Lets a later rerun recognize that
    #: file as stale regardless of *this* run's --output-filename/--compress
    #: choice, without comparing file mtimes -- a rebuild's freshly-rewritten
    #: per-TU file and the previous compaction's write can land in the same
    #: filesystem timestamp tick, which an mtime-based "which is newer" check
    #: cannot break correctly (Codex review, P2).
    last_compacted: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "abicheck_inputs_version": self.abicheck_inputs_version,
            "library": self.library,
            "version": self.version,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "binary": self.binary,
            "headers": list(self.headers),
            "compile_db": self.compile_db,
            "source_facts": list(self.source_facts),
            "exported_symbols": list(self.exported_symbols),
            "fact_set": dict(self.fact_set),
            "last_compacted": self.last_compacted,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> InputsManifest:
        def _str_list(key: str) -> list[str]:
            raw = d.get(key)
            return [str(x) for x in raw if x] if isinstance(raw, list) else []

        # A hand-written/third-party manifest's fact_set might not be a
        # mapping at all (e.g. a string) — dict(fs_raw) would raise before
        # `inputs validate` could produce a report, even though a malformed
        # optional field is supposed to degrade gracefully like everything
        # else here (Codex review, P2).
        fs_raw = d.get("fact_set")
        fact_set = dict(fs_raw) if isinstance(fs_raw, dict) else {}

        return cls(
            kind=_opt_str(d.get("kind"), INPUTS_KIND),
            abicheck_inputs_version=int(
                d.get("abicheck_inputs_version", ABICHECK_INPUTS_VERSION)
                or ABICHECK_INPUTS_VERSION
            ),
            library=_opt_str(d.get("library")),
            version=_opt_str(d.get("version")),
            created_by=_opt_str(d.get("created_by")),
            created_at=_opt_str(d.get("created_at")),
            binary=_opt_str(d.get("binary")),
            headers=_str_list("headers"),
            compile_db=_opt_str(d.get("compile_db")),
            source_facts=_str_list("source_facts"),
            exported_symbols=_str_list("exported_symbols"),
            fact_set=fact_set,
            last_compacted=_opt_str(d.get("last_compacted")),
        )


@dataclass
class IngestedInputs:
    """Result of folding a Flow-2 pack into an embeddable :class:`BuildSourcePack`."""

    manifest: InputsManifest
    pack: BuildSourcePack
    tu_count: int = 0
    diagnostics: list[str] = field(default_factory=list)


def is_inputs_pack(path: Path | str) -> bool:
    """Whether *path* is a Flow-2 ``abicheck_inputs/`` directory.

    A directory whose ``manifest.json`` declares ``kind: abicheck_inputs``. The
    explicit discriminator keeps this distinct from a :class:`BuildSourcePack`
    directory (``manifest.json`` with ``build_source_pack_version``), so
    ``merge`` can route a directory input to the right loader.
    """
    p = Path(path)
    manifest = p / INPUTS_MANIFEST_NAME
    if not (p.is_dir() and manifest.is_file()):
        return False
    try:
        with manifest.open(encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("kind") == INPUTS_KIND


def load_inputs_manifest(root: Path | str) -> InputsManifest:
    """Load and parse the pack manifest.

    Raises ``FileNotFoundError`` if absent, ``ValueError`` if *root* carries a
    manifest.json but it does not declare ``kind: abicheck_inputs`` (e.g. a
    :class:`~.pack.BuildSourcePack` directory, which uses a different manifest
    schema entirely) — without this check, ``InputsManifest.from_dict()``'s
    forward-compat ``kind`` default would silently accept it as a Flow-2 pack,
    letting a write path like :func:`~.inputs_emit.compact_inputs_pack` (removed)
    corrupt an unrelated directory's manifest (Codex review, P2).
    """
    root = Path(root)
    manifest_path = root / INPUTS_MANIFEST_NAME
    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"No abicheck_inputs manifest at {manifest_path}. Expected a Flow-2 "
            f"pack with a manifest.json declaring kind: {INPUTS_KIND}."
        )
    with manifest_path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{manifest_path} must contain a JSON object.")
    if data.get("kind") != INPUTS_KIND:
        raise ValueError(
            f"{manifest_path} does not declare kind: {INPUTS_KIND} — not a "
            "Flow-2 abicheck_inputs pack."
        )
    return InputsManifest.from_dict(data)


def _iter_source_fact_files(
    root: Path, manifest: InputsManifest, diagnostics: list[str] | None = None
) -> list[Path]:
    """Resolve the normalized source-fact files to read.

    Honours an explicit ``source_facts`` list in the manifest (each entry a file
    or a directory of ``*.jsonl``); otherwise scans the default
    ``source_facts/`` sub-directory. Entries are constrained to the pack root
    (absolute/escaping paths are refused, see :func:`_safe_pack_path`). Files are
    returned sorted for deterministic ingest order.
    """
    sink = diagnostics if diagnostics is not None else []
    explicit = bool(manifest.source_facts)
    entries = manifest.source_facts or [SOURCE_FACTS_DIR]
    files: list[Path] = []
    # A directory-scan entry that IS (or contains) the pack root -- e.g. a
    # hand-written manifest using source_facts: ["."] -- would otherwise
    # sweep the pack's own manifest.json into the "*.json" glob below as if
    # it were a (harmless-looking, empty) TU record: SourceAbiTu.from_dict()
    # never raises for it (none of its keys match SourceAbiTu's fields), so
    # it reads as silently valid. the former compact_inputs_pack's default
    # remove_originals=True then deletes it as a merged "original" --
    # destroying the pack's own manifest (Codex review, P2, reproduced
    # empirically: is_inputs_pack() returned False immediately after
    # compaction). Excluded by resolved identity, not name alone, so a
    # legitimately different file that merely happens to be named
    # "manifest.json" inside a *sub*directory the manifest never points a
    # scan at is unaffected.
    manifest_path_resolved = (root / INPUTS_MANIFEST_NAME).resolve()
    for entry in entries:
        target = _safe_pack_path(root, entry, sink)
        if target is None:
            continue
        before = len(files)
        is_existing_dir = target.is_dir()
        if is_existing_dir:
            # ``.jsonl`` is the canonical form; a ``.json`` array file is also
            # accepted so a producer that cannot stream lines still ingests.
            # A gzip-compressed sibling of either (P1 #22: post-build
            # compaction can gzip the merged file to shrink pack transfer
            # size) is read transparently — same decoded facts either way.
            found: list[Path] = []
            found.extend(target.glob("*.jsonl"))
            found.extend(target.glob("*.jsonl.gz"))
            found.extend(target.glob("*.json"))
            found.extend(target.glob("*.json.gz"))
            files.extend(f for f in found if f.resolve() != manifest_path_resolved)
        elif target.is_file():
            # An *explicitly* named file entry pointing at the manifest
            # itself (or a symlink resolving to it) is the same hazard as
            # the directory-scan case above, just via a different entry
            # shape -- only the glob results were filtered before, so this
            # branch still fell through unfiltered. Deliberately not
            # appended (rather than silently accepted): this leaves
            # len(files) == before below, which fires the existing
            # "resolved to no readable fact files" diagnostic and makes
            # the former compact_inputs_pack fail closed instead of unlinking the
            # pack's own manifest (Codex review, P2, reproduced
            # empirically).
            if target.resolve() != manifest_path_resolved:
                files.append(target)
        # An *explicitly named* entry that resolves to nothing at all (typo,
        # missing file/dir) must not vanish quietly and leave an L3-only
        # baseline claiming L4 facts (Codex review). The default auto-scan
        # may be empty. An *existing* directory currently holding zero
        # matching files is deliberately NOT flagged the same way: compaction
        # preserves a directory entry (besides SOURCE_FACTS_DIR itself, where
        # the merged file always lands) purely for future rediscoverability,
        # and remove_originals legitimately drains every file that WAS in it
        # on a successful merge -- flagging that as "resolved to nothing"
        # turned a fully successful, complete compaction into a spurious
        # validate warning (and CLI exit 1), and made a second compact() call
        # on the same pack fail closed forever, since that directory can
        # never repopulate itself (Codex review, P2, reproduced empirically
        # both ways). The pack-wide "zero readable TU records" diagnostic
        # still catches a genuinely fact-less pack.
        if explicit and len(files) == before and not is_existing_dir:
            sink.append(
                f"source_facts entry resolved to no readable fact files: {entry}"
            )
    # Re-validate each discovered file on its *resolved* path: a file inside an
    # in-pack directory can itself be a symlink pointing outside the pack, which
    # the per-entry guard above does not catch (Codex review). Drop any escapee
    # with a diagnostic so a third-party pack cannot pull runner-local facts in.
    root_resolved = root.resolve()
    safe: list[Path] = []
    for f in files:
        if not f.resolve().is_relative_to(root_resolved):
            sink.append(f"refused source-fact file escaping pack root: {f.name}")
            continue
        # A glob can match a non-regular entry (a directory named `old.jsonl`, a
        # FIFO from an unpacked archive); read_text() would error or block on it.
        # Skip with a diagnostic instead of aborting the ingest (Codex review).
        if not f.is_file():
            sink.append(f"skipped non-regular source-fact entry: {f.name}")
            continue
        safe.append(f)
    return sorted(set(safe))


def _parse_tu_records(
    text: str, source: str, diagnostics: list[str]
) -> list[SourceAbiTu]:
    """Parse one ``source_facts`` file into :class:`SourceAbiTu` records.

    Accepts JSON-Lines (one TU object per line, the preferred form), a single
    JSON array of TU objects, or a single TU object. Malformed lines are skipped
    with a diagnostic rather than aborting the whole ingest (forward-compat).
    """

    def _convert(obj: Any, where: str) -> SourceAbiTu | None:
        """Convert one record, skipping (not aborting) a schema-invalid TU.

        ``SourceAbiTu.from_dict`` / ``SourceEntity.from_dict`` require some keys
        (e.g. an entity ``id``), so a valid-JSON-but-schema-invalid record raises
        ``KeyError``. A bucket like ``"functions": "bad"`` (a string instead of
        a list of entity objects) is iterated character-by-character and each
        character reaches ``SourceEntity.from_dict``'s ``d.get(...)`` calls,
        raising ``AttributeError`` (``str`` has no ``.get``) instead — also
        schema-invalid, not a code bug (Codex review, P2). Treat all of these
        like a malformed line — one bad TU must not reject an otherwise usable
        pack (Codex review)."""
        try:
            return SourceAbiTu.from_dict(obj)
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            diagnostics.append(f"{where}: skipped schema-invalid TU record ({exc})")
            return None

    stripped = text.strip()
    if not stripped:
        return []
    # Whole-file JSON array or single object (non-JSONL producers): try parsing
    # the entire file first; a true JSON-Lines file with >1 record fails this and
    # falls through to the line-by-line path below.
    try:
        whole = json.loads(stripped)
    except ValueError:
        whole = None
    if isinstance(whole, list):
        out: list[SourceAbiTu] = []
        for i, x in enumerate(whole):
            if not isinstance(x, dict):
                diagnostics.append(f"{source}[{i}]: skipped non-object record")
                continue
            tu = _convert(x, f"{source}[{i}]")
            if tu is not None:
                out.append(tu)
        return out
    if isinstance(whole, dict):
        tu = _convert(whole, source)
        return [tu] if tu is not None else []
    tus: list[SourceAbiTu] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            # perf-ok: JSON-lines input: one parse per record is the work
            obj = json.loads(line)
        except ValueError as exc:
            diagnostics.append(
                f"{source}:{lineno}: skipped malformed JSON line ({exc})"
            )
            continue
        if isinstance(obj, dict):
            tu = _convert(obj, f"{source}:{lineno}")
            if tu is not None:
                tus.append(tu)
        else:
            diagnostics.append(f"{source}:{lineno}: skipped non-object record")
    return tus


def _read_text_maybe_gz(path: Path) -> str:
    """Read *path* as UTF-8 text, transparently decompressing a ``.gz`` file.

    Compression is execution policy, not fact content (P1 #22/#25): a gzip'd
    ``source_facts`` file decodes to the exact same JSON text a plain one
    would, so this is the only place a caller needs to know the file might be
    compressed.
    """
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return fh.read()
    return path.read_text(encoding="utf-8")


def read_source_fact_files(
    paths: Iterable[Path], *, diagnostics: list[str] | None = None
) -> list[SourceAbiTu]:
    """Read+parse an explicit list of source-fact files.

    The per-file half of :func:`read_source_facts`, split out so a caller
    that needs to control file resolution/order itself — e.g.
    :func:`~.inputs_emit.compact_inputs_pack` (removed) reading a stale prior-
    compaction output separately from fresh per-TU files so it can prefer
    the fresher record for a duplicate ``tu_id`` — reuses the same parsing
    without re-deriving the file list (Codex review, P2).
    """
    sink = diagnostics if diagnostics is not None else []
    tus: list[SourceAbiTu] = []
    for path in paths:
        try:
            text = _read_text_maybe_gz(path)
        # A truncated/corrupt .gz raises EOFError or zlib.error (decompression
        # failures), neither an OSError subclass; invalid-UTF-8 bytes (plain
        # or decompressed) raise UnicodeDecodeError, a ValueError subclass.
        # Each previously escaped this handler and aborted the whole read
        # pass instead of degrading to a per-file diagnostic like every other
        # malformed-input case here (CodeRabbit review, P2).
        except (OSError, EOFError, zlib.error, UnicodeDecodeError) as exc:
            sink.append(f"{path.name}: could not read/decompress ({exc})")
            continue
        tus.extend(_parse_tu_records(text, path.name, sink))
    return tus


def read_source_facts(
    root: Path | str,
    manifest: InputsManifest | None = None,
    *,
    diagnostics: list[str] | None = None,
) -> list[SourceAbiTu]:
    """Read every normalized per-TU dump from a pack's ``source_facts/`` files.

    When a *diagnostics* sink is supplied, per-record parse warnings (malformed
    or non-object lines that were skipped) are appended to it, so a caller can
    surface them instead of silently dropping bad TUs (Codex review).

    A directory-scan pack that was compacted and then reused for an
    incremental rebuild ends up with *both* the prior compaction's output
    (``manifest.last_compacted``, intentionally preserved — compaction only
    deletes the per-TU originals it merged, never its own prior output) and
    the freshly rebuilt per-TU files for since-changed TUs in
    ``source_facts/``. Without resolution every reader of this function
    (``validate``/``ingest``/``merge``) would see the same ``tu_id`` twice —
    once from the now-stale prior-compaction record, once from the fresh
    rebuild — and either misreport it as a pack-integrity duplicate or fold
    both the stale and fresh facts into one surface. Apply the same
    prior-vs-fresh supersession :func:`~.inputs_emit.compact_inputs_pack` (removed)
    applies at compaction time: a fresh record for a ``tu_id`` drops the
    prior compaction's record for that same ``tu_id``; prior records for
    TUs not since rebuilt are still carried forward (Codex review, P2).
    """
    root = Path(root)
    manifest = manifest or load_inputs_manifest(root)
    sink = diagnostics if diagnostics is not None else []
    # Captured before ANY discovery/read step below (mirrors
    # the former compact_inputs_pack's before_diag_count) -- _iter_source_fact_files()
    # itself can append a diagnostic (an explicitly-named source_facts entry
    # that resolves to no readable files, or an escaping/unsafe path) for
    # what may well be one of the *fresh* per-TU entries below. If that
    # diagnostic is not counted here, a rebuilt/removed TU whose fresh file
    # corresponds to the unresolved entry never shows up as "lossy" -- its
    # stale last_compacted record then survives untouched, hiding a real
    # discovery problem behind what looks like a clean carry-forward (Codex
    # review).
    fresh_before = len(sink)
    files = _iter_source_fact_files(root, manifest, sink)

    prior_files: list[Path] = []
    if manifest.last_compacted:
        candidate = _safe_pack_path(root, manifest.last_compacted, sink)
        if candidate is not None:
            candidate = candidate.resolve()
            prior_files = [f for f in files if f.resolve() == candidate]
    if not prior_files:
        return read_source_fact_files(files, diagnostics=sink)

    prior_set = set(prior_files)
    fresh_files = [f for f in files if f not in prior_set]
    # A fresh file that fails to read/parse degrades to a diagnostic (Codex
    # review above) rather than aborting, but its tu_id is then unknown --
    # meaning fresh_ids cannot be trusted to be *complete*. If some prior
    # record's tu_id happens to be the very TU that failed to reparse (e.g.
    # the rebuild really did change/remove something and the write raced or
    # truncated), silently carrying that prior record forward as "not
    # rebuilt, still current" would let stale evidence stand in for source
    # that actually changed, with only a generic "skipped malformed record"
    # diagnostic and no indication that specific TU's facts may now be wrong
    # (Codex review, P2, reproduced empirically). So a lossy fresh read
    # invalidates ALL prior-compaction carry-forward for this read, not just
    # the one TU we cannot identify -- matching the former compact_inputs_pack's
    # all-or-nothing fail-closed rule for a lossy read, rather than guessing
    # which subset of prior records might still be safe.
    fresh_tus = read_source_fact_files(fresh_files, diagnostics=sink)
    fresh_lossy = len(sink) > fresh_before
    fresh_ids = {tu.tu_id for tu in fresh_tus if tu.tu_id}
    prior_tus = read_source_fact_files(prior_files, diagnostics=sink)
    if fresh_lossy:
        sink.append(
            "a fresh source-fact file failed to read/parse; its true tu_id "
            "is unknown, so no prior-compaction record can be safely "
            "carried forward as still-current for this read (fix or remove "
            "the malformed file and retry)"
        )
        return fresh_tus
    surviving_prior = [tu for tu in prior_tus if tu.tu_id not in fresh_ids]
    return fresh_tus + surviving_prior


def _load_build_evidence(
    root: Path, manifest: InputsManifest, diagnostics: list[str]
) -> BuildEvidence | None:
    """Parse the pack's compile DB into L3 build evidence, if present."""
    rel = manifest.compile_db or DEFAULT_COMPILE_DB_REL
    compile_db = _safe_pack_path(root, rel, diagnostics)  # refuse absolute/escaping
    if compile_db is None or not compile_db.is_file():
        # An *explicitly named* compile DB that is absent must be reported — a typo
        # or stale pack would otherwise silently drop all L3 (Codex review). The
        # default auto-detect path is allowed to disappear quietly (None refused →
        # already diagnosed by _safe_pack_path).
        if manifest.compile_db and compile_db is not None:
            diagnostics.append(f"compile_db {rel}: file not found")
        return None
    try:
        return CompileDbAdapter(compile_db).collect()
    except Exception as exc:  # malformed compile DB → skip L3, keep ingesting
        diagnostics.append(f"compile DB {rel}: {exc}")
        return None


def _filter_tus_by_attribution(
    tus: list[SourceAbiTu],
    attribution: Mapping[str, frozenset[str]],
    expected_target_id: str,
) -> tuple[list[SourceAbiTu], int]:
    """ADR-053 D3: keep only TUs the attribution mapping ties to *expected_target_id*.

    Matches on the normalized ``.source`` path (the same normalization
    :func:`~.link_attribution.attribute_sources_to_targets` applies to every
    key it produces, so the two sides agree on shape) — fail-safe: a source
    absent from ``attribution`` entirely (unknown to both channels) is
    dropped, exactly like one attributed to a different target only.
    """
    from ..model.link_facts import normalize_source_path

    kept: list[SourceAbiTu] = []
    dropped = 0
    for tu in tus:
        identities = attribution.get(normalize_source_path(tu.source), frozenset())
        if expected_target_id in identities:
            kept.append(tu)
        else:
            dropped += 1
    return kept, dropped


def ingest_inputs_pack(
    root: Path | str,
    *,
    exported_symbols: Iterable[str] = (),
    attribution: Mapping[str, frozenset[str]] | None = None,
    expected_target_id: str | None = None,
) -> IngestedInputs:
    """Fold a Flow-2 ``abicheck_inputs/`` pack into an embeddable pack.

    Reads the normalized ``source_facts/*.jsonl`` (→ L4 surface via
    :func:`link_source_abi`), the optional ``build/compile_commands.json``
    (→ L3 :class:`BuildEvidence`), folds the L5 source graph, and stamps the
    coverage manifest. ``exported_symbols`` (union of the manifest's own list and
    the caller's) seed the L4 decl→symbol linking; when empty the surface is
    relinked against the artifact side's exports during ``merge`` (the existing
    A1 path). Pure parsing — never invokes a compiler.

    ``attribution``/``expected_target_id`` (ADR-053 D3) opt into safely
    projecting a build-wide pack onto one target: when both are given, a TU
    is kept only when :func:`~.link_attribution.attribute_sources_to_targets`
    (the caller-supplied ``attribution`` mapping) attributes its ``.source``
    to a set containing ``expected_target_id`` — a TU attributed to some
    *other* target is dropped, and — fail-safe — a TU with no attribution at
    all (unknown to both of the attribution module's channels) is dropped
    too, never silently kept on the assumption that "no signal" means "safe."
    Omitting either parameter (the default) ingests every TU exactly as
    before — this is purely additive, no existing caller's behavior changes.
    """
    root = Path(root)
    manifest = load_inputs_manifest(root)
    diagnostics: list[str] = []

    # Thread the diagnostics sink so skipped/malformed source-fact records are
    # surfaced in the extractor ledger + IngestedInputs, not silently dropped.
    tus = read_source_facts(root, manifest, diagnostics=diagnostics)
    # Kept out of `diagnostics` deliberately (CodeRabbit review, PR #632):
    # `diagnostics` drives ExtractorRecord.status ("ok" only when empty, see
    # below) on the premise that any diagnostic means a lossy/degraded read.
    # Attribution-scoping a build-wide pack down to one target is the
    # *intended* effect of passing attribution/expected_target_id, not a
    # lossy one -- folding its note into `diagnostics` would flip a fully
    # successful projected ingest to "partial" every time. Surfaced in
    # `detail` instead, below.
    attribution_note = ""
    if attribution is not None and expected_target_id is not None:
        tus, dropped = _filter_tus_by_attribution(tus, attribution, expected_target_id)
        if dropped:
            attribution_note = (
                f", {dropped} TU(s) excluded by attribution scoping to "
                f"{expected_target_id!r}"
            )
    exports = sorted(set(manifest.exported_symbols) | set(exported_symbols))

    surface = None
    if tus:
        # Preserve the TU target id when the pack describes a single target, so
        # the linked surface's `target_id` is set and the L5 graph emits the
        # BINARY_EXPORTS_SYMBOL target edges `localize_symbol()` needs (Codex
        # review). Ambiguous (multi-target) packs leave it empty.
        tu_targets = {tu.target_id for tu in tus if tu.target_id}
        target_id = next(iter(tu_targets)) if len(tu_targets) == 1 else ""
        surface = link_source_abi(
            tus,
            exported_symbols=exports,
            library=manifest.library,
            target_id=target_id,
        )

    build_evidence = _load_build_evidence(root, manifest, diagnostics)
    has_build = build_evidence is not None and bool(
        build_evidence.compile_units or build_evidence.targets
    )

    graph = None
    if surface is not None or has_build:
        from .source_graph_build import build_source_graph
        from .source_graph_build_source_abi import mark_source_edges_extractor_coverage

        graph = build_source_graph(
            build_evidence or BuildEvidence(), source_abi=surface
        )
        # No call/type-graph replay ever runs for an ingested Flow-2 pack (pure
        # parsing, ADR-035 D5) -- translate a confirmed-complete source_edges
        # rollup into the same extractor-pass coverage a replay would have
        # recorded, or the decl-dependency crosscheck reads "never ran" and
        # suppresses a real finding as a coverage artifact (Codex review).
        mark_source_edges_extractor_coverage(graph, surface)
        graph.finalize()

    extractor = ExtractorRecord(
        name="abicheck_inputs",
        version=str(manifest.abicheck_inputs_version),
        # Any skipped record (a diagnostic) means the ingest was lossy → partial.
        status="ok" if (tus or has_build) and not diagnostics else "partial",
        detail=(
            f"Flow-2 ingest: {len(tus)} source-fact TUs"
            + (
                f", L3 from {manifest.compile_db or DEFAULT_COMPILE_DB_REL}"
                if has_build
                else ""
            )
            + (f", {len(diagnostics)} skipped/diagnostic" if diagnostics else "")
            + attribution_note
            + (f" (produced by {manifest.created_by})" if manifest.created_by else "")
        ),
        diagnostics=list(diagnostics),
    )
    coverage = build_inline_coverage(
        build_evidence or BuildEvidence(), has_build, surface, graph, [extractor]
    )

    pack = BuildSourcePack(
        root=Path(""),
        manifest=BuildSourceManifest(
            abicheck_version="",
            created_at=_dt.datetime.now(_dt.UTC).isoformat(),
            extractors=[extractor],
            coverage=coverage,
        ),
        build_evidence=build_evidence,
        source_abi=surface,
        source_graph=graph,
    )
    return IngestedInputs(
        manifest=manifest, pack=pack, tu_count=len(tus), diagnostics=diagnostics
    )


def is_inputs_pack_dir(path: Path | None) -> bool:
    """The ``None``/``is_dir`` guard around :func:`is_inputs_pack` (ADR-035 D5).

    :func:`is_inputs_pack` assumes a real directory; nearly every caller has a
    ``Path | None`` that may name anything. That guard was copied privately
    into three modules (``cli_buildsource_helpers``, ``buildsource/l2_seed``,
    ``cli_dump_dry_run_build_query``) because the original lived in the CLI
    layer and engine-side code could not import upward. ADR-061 Phase 3 moved
    it here, beside the predicate it guards.
    """
    if path is None or not path.is_dir():
        return False
    return is_inputs_pack(path)


def is_any_pack_dir(path: Path | None) -> bool:
    """True for either pack shape — a classic ``BuildSourcePack`` or a Flow-2 pack.

    The named form of the ``is_pack_dir(p) or is_inputs_pack_dir(p)`` idiom,
    which callers were re-spelling at seven sites. They overwhelmingly want
    "is this pre-collected evidence to load, rather than a tree to extract
    from", and that question does not care which shape answered it.

    Lives here rather than in ``pack_shape`` beside ``is_pack_dir`` because
    this module may depend on that leaf but not the reverse — see
    ``pack_shape``'s own docstring for the cycle that forces the direction.
    """
    from .pack_shape import is_pack_dir

    return is_pack_dir(path) or is_inputs_pack_dir(path)
