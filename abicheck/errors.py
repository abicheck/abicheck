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

"""Structured error hierarchy for abicheck.

All public exceptions inherit from AbicheckError, which itself extends
the built-in Exception class for easy catch-all error handling.

SuppressionError inherits both AbicheckError and ValueError so that
existing code catching ValueError continues to work without changes.
"""

from __future__ import annotations


class AbicheckError(Exception):
    """Base exception for all abicheck-specific errors."""


class ValidationError(AbicheckError, ValueError):
    """Raised when input data fails validation (schema, format, length limits).

    Inherits ValueError for backward compatibility with existing code that
    catches ValueError.
    """


class UnsupportedArtifactError(ValidationError):
    """Raised when an input artifact is one this build cannot analyze at all
    (a binary container format the dumper has no backend for) -- ADR-065
    D6's ``unsupported`` acquisition state, as opposed to an artifact that
    *should* have worked and failed (``failed``, also an operational error).

    A :class:`ValidationError` subclass so every existing ``except
    ValidationError`` translation (Tier-2 usage-error handling) is
    unchanged; the release fan-out catches it ahead of that to record the
    member as ``unsupported`` rather than as an ``ERROR`` crash.
    """


class SnapshotError(AbicheckError, RuntimeError):
    """Raised when an ABI snapshot cannot be loaded or parsed.

    Inherits RuntimeError for backward compatibility with existing code that
    catches RuntimeError from snapshot extraction.
    """

    #: The producing tool's full, untruncated diagnostics when a header parse
    #: failed (the unparseable-header fallback attributes errors from them).
    stderr: str | None = None
    #: Set when this error is the original-mode failure of a language-mode
    #: retry (``--lang c`` retried as C++) that also failed: the mode was not
    #: the cause, so the failure stays attributable to a header.
    language_retry_failed: bool = False
    #: The retry's diagnostics, preferred for header attribution.
    attribution_stderr: str | None = None


class HeaderToolchainError(SnapshotError):
    """Raised when a header-scoped source-mode parse fails on a known,
    diagnosable host-toolchain mismatch (plan G16).

    A subclass of :class:`SnapshotError` — existing ``except SnapshotError``
    handling still catches it unchanged — but a dedicated class so a caller
    that wants to branch on "this failure carries an actionable, precise
    remediation" (e.g. a sized-float/``__assume__``/``--lang c`` signature
    :func:`abicheck.dumper._castxml_failure_hint` recognised) can do so,
    instead of treating every castxml failure as equally opaque. The
    remediation text is already folded into the exception message.
    """


class UnusableInputError(SnapshotError):
    """Raised when a file the user supplied cannot be read as what it claims to
    be: a corrupt or truncated binary, a snapshot or bundle document that does
    not decode, or one written by a newer schema.

    The CLI reports it as a usage error (exit 64). A plain
    :class:`SnapshotError` is an analysis that failed on a usable input -- a
    header parse, a missing toolchain -- and stays exit 1.
    """


class MalformedSnapshotError(UnusableInputError, TypeError, ValueError):
    """Raised when a stored snapshot document has the wrong shape: a required
    key is missing or a node has the wrong JSON type.

    A :class:`SnapshotError` for every reader that reports a bad snapshot,
    and also a ``TypeError``/``ValueError`` -- the "malformed package" signal
    the storage layer's callers already catch (``abicheck/storage/AGENTS.md``,
    invariant 6) -- so translating a decoder's bare ``KeyError`` or
    ``AttributeError`` into it narrows what escapes without changing what any
    existing ``except`` clause catches. Raised by
    :func:`abicheck.storage.malformed_document.malformed_document_errors` and,
    with the file named, by the operand boundary
    ``workflows.unusable_input.reading_supplied_file``.
    """


class IncompatibleSnapshotSchemaError(UnusableInputError):
    """Raised when a persisted snapshot's ``schema_version`` is both newer
    than this reader's ``serialization.SCHEMA_VERSION`` and at or above
    ``serialization._MIN_SCHEMA_VERSION_REQUIRING_HARD_REJECTION`` (ADR-050
    D1).

    A subclass of :class:`SnapshotError` — existing ``except SnapshotError``
    handling still catches it unchanged, the same precedent
    :class:`HeaderToolchainError` already documents — rather than a bare
    sibling of :class:`AbicheckError` that would fall through
    ``cli_resolve.py``'s existing ``except ValidationError, SnapshotError``
    translation and surface as an unhandled internal failure instead of a
    clean usage error.

    Below that threshold, ``snapshot_from_dict`` keeps today's lenient
    warn-and-continue behavior for an ordinary additive schema bump — this
    error exists only for the specific class of field (starting with
    ``ExtractionContract``) where silently reading past an unrecognized,
    verdict-blocking field would let an old reader compare two
    possibly-incomparable snapshots and produce an ordinary, wrong verdict.
    """


class ProfileMismatchError(AbicheckError):
    """Raised by :func:`abicheck.comparability.check_contracts_comparable`
    when both sides of a compare carry a ``profile_fingerprint`` and it
    differs (ADR-050 D2) — the two snapshots' resolved compile context
    (compiler/macros/include-search inputs) is not comparable, so ``compare``
    must report ``not_comparable`` instead of producing any verdict.
    """

    #: The refusal's kind as every report spells it (ADR-050 D2).
    not_comparable_kind = "profile_mismatch"


class ScopeMismatchError(AbicheckError):
    """Raised by :func:`abicheck.comparability.check_contracts_comparable`
    when both sides of a compare do not cover the same declared surface, so
    ``compare`` must report ``not_comparable`` instead of producing any
    verdict. Two independent causes:

    - Both sides carry a ``scope_fingerprint`` and it differs (ADR-050 D2)
      — a manifest/CLI-flag drift between two extraction runs.
    - Both sides carry an explicit, differing
      :attr:`abicheck.model.AbiSnapshot.dependency_scope` (schema v18) — one
      side excludes toolchain/system-header declarations
      (``dumper_scoping.py``, ``dump``'s default) and the other does not.
    """

    #: The refusal's kind as every report spells it (ADR-050 D2).
    not_comparable_kind = "scope_mismatch"


class ManifestValidationError(AbicheckError, ValueError):
    """Raised by :func:`abicheck.dump_manifest.load_manifest` for any
    parse-time schema violation of a ``--dump-manifest`` YAML document
    (ADR-050 D3): an unknown field, a duplicate mapping key, a duplicate TU
    ``name``, the ``contributes_to_abi=True ⇒ required=True`` invariant, a
    manifest-declared ``frontend_context`` other than ``"host"`` (Phase D,
    not this phase, adds a real selector for ``"device"``), or a malformed
    field value.

    Inherits ValueError for the same backward-compatibility reason
    :class:`SuppressionError`/:class:`PolicyError` do — a generic ``except
    ValueError`` around manifest loading still catches it. Deliberately not
    a subclass of :class:`SnapshotError`: this fires before any extraction
    is even attempted, over the manifest document alone, the same
    parse-time-vs-extraction-time distinction :class:`ProfileMismatchError`/
    :class:`ScopeMismatchError` draw against :class:`SnapshotError`.
    """


class AmbiguousLibraryMatchError(AbicheckError, ValueError):
    """Raised by :func:`abicheck.binary_utils.build_match_map` when two or
    more candidate files for one canonical library key are indistinguishable
    except by storage encoding (e.g. a plain ``libfoo.abicheck.json`` and a
    stale ``.gz``/``.zst`` sibling left over from a previous release, ADR-059)
    -- there is no information left in the filename to break the tie
    correctly, so this fails closed instead of guessing (Codex review, PR
    #699, second round on the same fix).

    A plain :class:`AbicheckError`/:class:`ValueError`, not a CLI-specific
    exception: :func:`build_match_map` is a pure matching primitive with
    callers outside any Click command (e.g. ``bundle_side_input.py``).
    The release resolution raises it unchanged and the CLI boundary
    (``frontends.cli.release_compare_request``) translates it.
    """


class AmbiguousVariantSelectionError(AbicheckError, ValueError):
    """Raised by :func:`abicheck.project_snapshot_legacy.
    materialize_release_variant_artifacts` when a stored ``ProjectSnapshot``
    package operand does not declare exactly one variant and the caller
    named none -- there is nothing to select from (zero declared) or no way
    to choose (several declared), so this fails closed rather than guessing.

    Deliberately states the *fact* and carries :attr:`variant_ids`, without
    naming any CLI flag: which side of a comparison this package is (and so
    whether the fix is ``--variant old=`` or ``--variant new=``) is knowable
    only at the front end that resolved the two operands, not in the engine
    (Codex review, PR #1184, second round -- an earlier fix hard-coded
    ``old=`` here and so misdirected a caller whose *NEW* operand was the
    ambiguous one). ``frontends.cli.release_compare_request`` catches this and re-raises ``click.UsageError`` with the
    side-correct example appended, the same engine-error/CLI-wrapper split
    :class:`AmbiguousLibraryMatchError` already uses.

    A plain :class:`ValueError` subclass, so every pre-existing
    ``except ValueError`` handler around variant resolution keeps catching
    it unchanged.
    """

    def __init__(self, message: str, variant_ids: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        #: The variant ids the package *does* declare -- possibly empty.
        self.variant_ids = variant_ids


class TuMergeError(SnapshotError):
    """Raised by :func:`abicheck.tu_merge.merge_fragments` when two
    translation-unit fragments from one manifest-driven dump declare the
    same :func:`abicheck.tu_fragment.entity_key` in a way that cannot be
    trivially reconciled (ADR-050 D4, G32 Phase C).

    A subclass of :class:`SnapshotError` — existing ``except SnapshotError``
    handling around ``dump()``/``compare()`` already treats it as an
    ordinary extraction failure, the same precedent :class:`HeaderToolchainError`/
    :class:`IncompatibleSnapshotSchemaError` already document, matching the
    ADR's own "producing an extraction failure the same way a required TU's
    compile failure already does" (D3). ``code`` is one of:

    - ``"INCONSISTENT_DECLARATION"`` — two TUs' declarations for the same
      entity disagree in a way that isn't a forward-declaration/definition
      pair, a plain redeclaration, or a default-argument-only difference
      (e.g. differing return type, layout, or calling convention).
    - ``"HETEROGENEOUS_ABI_CONTEXT"`` — the manifest's *declared*
      compiler/target is uniform (``dump_manifest.py``'s parse-time rule
      already guarantees that, D3), but the TUs were extracted by
      different AST producers -- e.g. ``--ast-frontend auto``'s per-TU
      fallback landed one TU on castxml and another on clang within the
      same manifest.

    These are extraction-time conflict codes, not
    :class:`~abicheck.checker_policy.ChangeKind` members, despite reading
    like one — see :mod:`abicheck.tu_merge`'s module docstring for why.
    """

    def __init__(
        self,
        message: str,
        *,
        code: str,
        entity_key: tuple[str, str],
        tu_names: tuple[str, ...],
    ) -> None:
        super().__init__(message)
        self.code = code
        self.entity_key = entity_key
        self.tu_names = tu_names


class AstContextMissingError(SnapshotError):
    """Raised by :mod:`abicheck.sycl_context` when no decoded AST context
    matches the requested ``frontend_context`` ``kind`` (ADR-050 D5, G32
    Phase D) — either a DPC++-capable invocation's document stream contains
    zero contexts of the requested ``kind`` (e.g. only a ``device`` context
    when ``host`` was requested, or a broken/truncated toolchain invocation
    decoded to nothing), or the invocation was positively identified as a
    plain, non-SYCL frontend and something other than the default ``host``
    was requested — there is no device-context stream to select from at
    all in that case, the same underlying condition.

    A subclass of :class:`SnapshotError` — existing ``except SnapshotError``
    handling around ``dump()``/``compare()`` already treats it as an
    ordinary extraction failure, the same precedent :class:`HeaderToolchainError`
    documents. A dedicated class (rather than a bare :class:`SnapshotError`)
    so a caller building a remediation message can distinguish "nothing to
    select" from :class:`AstContextAmbiguousError`'s "too much to select
    from without a tiebreaker" — the two need different guidance.
    """


class AstContextAmbiguousError(SnapshotError):
    """Raised by :mod:`abicheck.sycl_context` when more than one decoded AST
    context shares the requested ``frontend_context`` ``kind`` (ADR-050 D5,
    G32 Phase D) — e.g. a multi-target DPC++ invocation producing two
    distinct ``device`` contexts for different offload targets. There is no
    implicit tiebreaker; the caller must narrow the request (e.g. to a
    specific target) rather than have one context silently chosen for them.

    A subclass of :class:`SnapshotError`, mirroring :class:`AstContextMissingError`'s
    reasoning for why existing ``except SnapshotError`` handling still
    catches it unchanged while remaining a dedicated, branchable class.
    """


class HeaderCompileContextAmbiguousError(SnapshotError):
    """Raised by :mod:`abicheck.buildsource.header_compile_context` (P0.3) when
    two or more L3 ``CompileUnit``s that reference a public header disagree on
    an ABI-relevant compile-context field (``-std=``, target triple, defines/
    undefines, include search order, sysroot, or an ABI-relevant flag such as
    ``-fPIC``/``-fno-omit-frame-pointer``).

    Mirrors :class:`AstContextAmbiguousError`'s reasoning: there is no sound
    "just pick one" tiebreaker for genuinely disagreeing evidence, so the
    single-context L3→L2 threading fails closed instead of silently deriving
    a header AST from one TU's context while another, differently-configured
    TU also compiles the same header. The caller must narrow the input (e.g.
    a ``compile_db_filter``, or an explicit ``--gcc-options``/``compile:``
    block override that pins the ambiguous field) rather than have one
    compile unit's context silently chosen for them.

    A subclass of :class:`SnapshotError` — existing ``except SnapshotError``
    handling around ``dump()``/``compare()`` (``cli_resolve.py``) already
    converts it to a clean ``click.ClickException`` instead of a raw
    traceback.
    """


class UnsupportedCastxmlVersionError(SnapshotError):
    """Raised when a CastXML build outside the supported version range would
    be used for an authoritative L2 scan, before any header is parsed.

    A subclass of :class:`SnapshotError` — existing ``except SnapshotError``
    handling still catches it unchanged. See :mod:`abicheck.extract.headers.castxml.policy`
    for the version range and the explicit ``allow_unsupported`` override
    that turns this hard failure into a degraded, clearly-flagged snapshot
    instead.
    """


class SuppressionError(AbicheckError, ValueError):
    """Raised for invalid suppression rules or patterns.

    Inherits ValueError for backward compatibility with existing code that
    catches ValueError from SuppressionEngine.
    """


class PolicyError(AbicheckError, ValueError):
    """Invalid policy configuration.

    Inherits ValueError for backward compatibility with existing code that
    catches ValueError from policy validation.
    """


class PackManifestError(AbicheckError, ValueError):
    """Invalid ADR-049 D8 compatibility/contract/gate pack manifest.

    A sibling of :class:`PolicyError`, not a subclass -- a pack manifest is a
    distinct configuration artifact from a ``--policy-file`` document (ADR-049
    D8: "Policy bases, rule packs, gate packs, contract/language packs ... are
    distinct"), even though both are hard load-time errors for the same
    reason (an unknown ``ChangeKind`` slug must never be silently skipped).
    Inherits ValueError for the same backward-compatible catch-all reason
    every other error in this module does.
    """


class ReleaseOperandError(ValidationError):
    """Raised when a directory/package release operand cannot be resolved.

    An unrecognized package format, a directory holding no supported ABI
    input, an operand that is neither file nor directory, or a stored
    ``ProjectSnapshot`` package whose requested variant is ambiguous,
    collides, or cannot be read.

    Every one of these used to be raised from inside the resolution as a
    ``click.UsageError``/``click.ClickException``, which is what kept the
    release fan-out's pre-execution half reachable only from a Click
    command: an engine module may not import ``click`` (the
    ``engine-cli-boundary`` gate), and a Python caller with no Click
    context received an undocumented exception type. The resolution
    (``workflows.release_inputs``) raises this instead; translating it to a
    ``click.UsageError`` with the same message is the CLI boundary's job
    (``frontends.cli.release_compare_request``), so the exit code and text
    a user sees are unchanged.

    A :class:`ValidationError` subclass, so every existing ``except
    ValidationError`` usage-error translation already covers it.

    **Two subclasses, because the CLI's two exit codes are a real
    distinction, not an accident of which ``click`` type each site happened
    to raise.** Raised bare (or as :class:`ReleaseOperandContentError`), this
    is a fact about the operand's *content* -- an unrecognized package
    format, a directory holding nothing readable -- which the CLI reports as
    a ``click.ClickException``, exit ``1``. :class:`ReleaseOperandUsageError`
    is a fact about what the *caller asked for* -- an ambiguous or
    unselectable stored-package variant -- which the CLI reports as a
    ``click.UsageError``, exit ``64``. Both were already those two exit codes
    before the resolution moved engine-side, and a caller catching the base
    class gets both.
    """


class ReleaseOperandContentError(ReleaseOperandError):
    """The operand's own content cannot be resolved (CLI exit ``1``).

    An explicit name for the bare-``ReleaseOperandError`` case above, so a
    raise site states which exit code it means instead of relying on the
    absence of a subclass.
    """


class ReleaseOperandUsageError(ReleaseOperandError):
    """What the caller asked for cannot be honored (CLI exit ``64``).

    Today: a stored ``ProjectSnapshot`` package whose requested variant is
    ambiguous, collides, or cannot be read -- the case that previously
    raised ``click.UsageError`` from inside the resolution.
    """


class PlanningError(AbicheckError, ValueError):
    """Raised by :func:`abicheck.workflows.plan.AnalysisPlanner.resolve` when a
    request cannot be satisfied by any resolved collector/backend combination
    (ADR-063 D4/Phase 4).

    An :class:`~abicheck.workflows.plan.AnalysisPlan` is built *before* any
    extraction runs — no collector or header-AST backend has been invoked yet
    — precisely so a request that names an evidence input a resolved side
    cannot use is rejected up front, with a named reason, instead of silently
    accepted and then dropped somewhere inside extraction with no diagnostic
    at all (the failure mode this decision exists to close; see
    ``docs/contribute/known-gaps.md``'s ``build_targets`` (``.abicheck.yml``'s
    ``build.targets`` -- the CLI's own ``dump --build-target`` flag was
    later removed) + pre-captured Bazel ``aquery``/``cquery`` entry for the
    motivating case).

    Carries every failed requirement found for the request, not only the
    first — :attr:`failures` is a non-empty tuple of
    :class:`~abicheck.workflows.plan.PlanningFailure`, each naming what was
    *requested* and *why* no resolved combination can honour it.

    Inherits ``ValueError`` for the same backward-compatibility reason every
    other error in this module does — a generic ``except ValueError`` around
    request resolution still catches it.
    """

    def __init__(self, failures: tuple[object, ...]) -> None:
        self.failures = failures
        message = "; ".join(str(f) for f in failures)
        super().__init__(f"request cannot be satisfied: {message}")


class UseCaseManifestError(AbicheckError, ValueError):
    """Raised by :func:`abicheck.policy.use_cases.load_use_case_manifest` for
    a structurally malformed ``impact-use-cases.yaml`` document (G29 Phase 4
    slice 2, ADR-057 amendment): not a YAML list at the top level, an entry
    that isn't a mapping, or an entry with a missing/blank ``use_case`` name.

    Inherits ValueError for the same backward-compatibility reason
    :class:`PolicyError`/:class:`ManifestValidationError` do. Deliberately a
    sibling of those, not a subclass: an ``impact-use-cases.yaml`` document is
    a distinct, unrelated configuration artifact (declared consumer use
    cases, not verdict policy or a dump manifest).

    A single manifest entry naming an ``entrypoints`` symbol the library
    graph cannot resolve is **not** this error — that degrades silently to
    "no node/edge for this entry", per the same "absence, never a wrong
    answer" discipline :mod:`abicheck.impact.consumer_graph` already follows
    (ADR-057). This error is only for the manifest document itself being
    unreadable as the schema it claims to be.
    """


class SemanticIrAuthorityError(SnapshotError):
    """Raised when an ``AbiSnapshot``'s real ``SemanticIR`` disagrees with a
    legacy sidecar identity the same producer wrote for the same
    declaration (ADR-063 Track T3, "typedef/constant authority cutover").

    Before T3, ``compare/typedefs.py``/``compare/constants.py`` built both
    an IR-backed and a legacy-projected index on every comparison and used
    the IR only when it exactly reproduced the legacy one -- a producer bug
    that left the two representations out of step was invisible, silently
    absorbed by falling back to the legacy projection. Once the IR is the
    sole comparison-time source for a snapshot that carries one, there is
    no such fallback left to hide that bug behind: this error is raised at
    snapshot construction (``AbiSnapshot.__post_init__``), the one point
    where both representations are still available to check against each
    other, so a real disagreement is a loud failure at the load boundary
    rather than a silently-wrong comparison result downstream.
    """


class ExtractionSecurityError(AbicheckError):
    """Raised when archive extraction encounters a security violation.

    Triggered by path traversal attempts, symlinks escaping the extraction
    root, or other unsafe archive member paths.
    """

    def __init__(self, member_path: str, reason: str) -> None:
        self.member_path = member_path
        self.reason = reason
        super().__init__(f"Unsafe archive member '{member_path}': {reason}")
