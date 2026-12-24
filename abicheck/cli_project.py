# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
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

"""CLI — the ``project`` group: advanced multi-target project integration
(ADR-047, consolidated per ADR-054's CLI-organization review).

``project`` is the single root command for the ADR-047 project-integration
lifecycle (project config -> build output -> run plan -> per-target checks
-> aggregate gate). It replaces three former *separate* root command groups
(``project-targets``, ``build-output``, ``run-plan``) that each promoted one
intermediate pipeline artifact to its own top-level verb — CLAUDE.md's
"Adding a new top-level command" bar now requires a new root command's
operand to be a user-facing domain object, not an internal transport
artifact, and grouping the three under one advanced-integration namespace is
how that bar is satisfied here without losing any of the three checks:

\b
  project validate        was: project-targets validate, build-output
                          validate, and project validate-use-cases —
                          one command over three input schemas (plan
                          Phase 7p)
  project plan            was: run-plan generate

Two former subcommands are **not** carried forward as public CLI surface:
``build-output baseline-libraries`` (a wire-format adapter for exactly one
GitHub Action's input, not a general project-integration operation — its
underlying :func:`~abicheck.buildsource.baseline_publish.derive_baseline_libraries`
stays a library function callers invoke directly) and ``run-plan
to-aggregate-manifest`` (a pure intermediate-format conversion now folded into
``aggregate --manifest``, which recognizes the plan by its own schema, so a
caller never has to know the projection exists).

Split out of :mod:`abicheck.cli` per the sibling-module pattern; imported for
side-effect at the bottom of :mod:`abicheck.cli` so ``@main.group``/
``@project_group.command`` run.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from .buildsource.build_output import (
    BuildOutput,
    load_build_output,
    validate_build_output,
)
from .buildsource.project_targets import ProjectTargetsConfig
from .buildsource.project_targets_validation import validate_project_targets
from .buildsource.run_plan import generate_run_plan
from .buildsource.validation_input import (
    ValidationInputError,
    ValidationInputKind,
    classify_validation_input,
)
from .cli import main
from .cli_options import export_options, policy_option, verbose_option
from .errors import UnusableInputError
from .frontends.cli.options.export import ExportSet
from .frontends.cli.options.label import history_label_option
from .frontends.cli.project_capture_baselines import (
    capture_baselines_cmd,
    prepare_frontends_cmd,
)
from .frontends.cli.project_capture_variants import capture_variants_cmd
from .frontends.cli.project_pack_baselines import pack_baselines_cmd
from .frontends.cli.runtime import _setup_verbosity, emit_export_set
from .workflows.extraction import (
    BindingsFile,
    BindingsFileError,
    check_profile_bindings_resolve,
    check_profile_toolchain_constraints,
    load_bindings_file,
)
from .workflows.gate import resolve_compare_not_comparable_exit_decision
from .workflows.history import (
    HistoryError,
    HistoryNotComparableError,
    run_history_request,
)


@main.group("project")
def project_group() -> None:
    """Advanced multi-target project integration.

    \b
    Subcommands:
      validate         Check one project-integration document: a project
                       config, an abicheck-build/ directory, or an
                       impact-use-cases.yaml manifest.
      plan             Derive run-plan.json from .abicheck.yml + build-output.json.
      history          Derive lifecycle events + coverage from N stored snapshots.
      capture-variants Capture every declared bundle_variants: variant into
                       one ProjectSnapshot package.
      pack-baselines   Share compressed sections across client baselines.
      capture-baselines Capture, validate and pack a client matrix's baselines.
      prepare-frontends Check/prepare the header frontends a client matrix selects.

    Most libraries never need this group — it exists for projects that check
    several targets/build profiles/baseline channels together, wired through
    the reusable ``check-project.yml`` GitHub Actions workflow. A single
    library checking one artifact just uses ``dump``/``compare``.

    A whole product (several interdependent libraries) is compared with
    directory or package ``compare``, which sees every cross-library edge in
    one invocation.
    """


# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# project validate — one command, three input schemas (plan Phase 7p)
#
# Was three subcommands (``validate``, ``validate-build``,
# ``validate-use-cases``): one question over three schemas, each with its
# own copy of --format/-o/-v. Dispatch is by validated schema discriminator
# or recognized directory contract, never by filename — buildsource/
# validation_input.py owns it and says why that is load-bearing.
# Recognizing a document authorizes nothing: --toolchain-bindings stays
# explicitly supplied.
# --------------------------------------------------------------------------


@project_group.command("validate")
@click.argument(
    "input_path",
    metavar="INPUT",
    type=click.Path(exists=True, path_type=Path),
    default=".abicheck.yml",
)
@export_options(["text", "json"], default_format="text")
@click.option(
    "--toolchain-bindings",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help=(
        "Path to a trusted toolchain-bindings file (schema "
        "abicheck.toolchain-bindings/v1) to additionally check every "
        "declared profiles.<id>.compile.binding (and consumer_compile.binding) "
        "resolves, and — when compiler_family/compiler_version/target is also "
        "declared — that the resolved executable's probed identity actually "
        "matches. Loaded only from this explicit path — never auto-discovered, per the untrusted-config trust boundary "
        "ProfileCompileSpec.binding documents. Applies to a project config; "
        "supplying it with any other INPUT is a usage error."
    ),
)
@verbose_option
def project_validate_cmd(
    input_path: Path,
    exports: ExportSet,
    toolchain_bindings: Path | None,
    verbose: bool,
) -> None:
    """Validate INPUT, a project-integration document.

    INPUT defaults to ``.abicheck.yml``. Which validation runs is decided by
    INPUT's own shape, never by its name:

    \b
      a YAML mapping           -> a project config's targets:/bundles:/
                                  profiles:/baseline: block
      a directory, or a
      build-output.json        -> that build output
      a YAML list              -> an impact-use-cases.yaml manifest

    **Project config.** Every target's ``kind``-specific required fields are
    set (and no kind-inappropriate field is); ``app-consumer``/
    ``plugin-contract`` targets' ``library`` resolves to a real
    ``kind: library`` target; every ``bundle:`` reference and bundle
    membership resolves and agrees; every ``checks[].channel`` resolves to a
    declared baseline channel (or is the ``"none"`` no-baseline sentinel);
    ``checks[].depth``/``gate_mode`` are valid; every ``checks[].profiles``
    entry resolves to a declared profile; every id is a valid,
    ``check_id``-embeddable identifier. With ``--toolchain-bindings``, also
    checks every declared ``profiles.<id>.compile.binding``/
    ``consumer_compile.binding`` resolves against that file, and that a
    resolved binding's probed compiler identity matches any declared
    ``compiler_family``/``compiler_version``/``target`` (G34 Phase A; MSVC
    bindings are skipped — see ``abicheck.buildsource.toolchain_probe``'s
    module docstring). Structural/type errors in the YAML itself fail
    immediately as a usage error; the validation report covers
    cross-reference/semantic issues on an already-well-formed block.

    **Build output.** Every declared public/generated header root is
    non-empty; every target's binary exists and matches its digests[] entry;
    ``evidence.projection`` is 'declared' for every target that has evidence
    ('inferred' is schema-reserved for a future attribution mechanism and is
    always rejected); no evidence pack is referenced by more than one
    target, and a referenced pack's own identity (manifest.library or a
    tagged TU's target_id) agrees with the specific target using it.

    **Use-case manifest.** Structure only: a well-formed YAML list of use
    cases, where a non-mapping entry, an unrecognized field, or a
    missing/blank ``use_case`` name is a usage error. Attributing a real
    comparison's findings to the use cases that reach them is ``abicheck
    compare --use-cases MANIFEST`` — reported beside every other finding,
    not a second diffing surface inside a validator.

    \b
    Exit codes: 0 valid (warnings may still be present) · 1 validation
    errors · 64 usage error (INPUT unreadable, not a recognizable
    project-integration document, or failing strict parsing).
    """
    _setup_verbosity(verbose)

    try:
        kind, target = classify_validation_input(input_path)
    except ValidationInputError as exc:
        raise click.UsageError(str(exc)) from exc

    if (
        toolchain_bindings is not None
        and kind is not ValidationInputKind.PROJECT_CONFIG
    ):
        raise click.UsageError(
            "--toolchain-bindings applies to a project config; "
            f"{input_path} is a {kind.value}."
        )

    if kind is ValidationInputKind.EMPTY_DOCUMENT:
        ok, payload, text = _validate_empty_document(target, toolchain_bindings)
    elif kind is ValidationInputKind.PROJECT_CONFIG:
        ok, payload, text = _validate_project_config(target, toolchain_bindings)
    elif kind is ValidationInputKind.BUILD_OUTPUT:
        ok, payload, text = _validate_build_output(target)
    else:
        ok, payload, text = _validate_use_case_manifest(target)

    emit_export_set(
        exports, lambda fmt: json.dumps(payload, indent=2) if fmt == "json" else text
    )

    sys.exit(0 if ok else 1)


def _report_lines(header: str, report: object) -> list[str]:
    """Render a validation report's errors/warnings — shared by the two
    report-producing kinds, which had byte-identical copies of this."""
    errors = list(getattr(report, "errors", []))
    warnings = list(getattr(report, "warnings", []))
    lines = [header]
    if not errors:
        lines.append("OK — no errors.")
    else:
        lines.append(f"FAILED — {len(errors)} error(s):")
        lines.extend(f"  - {e}" for e in errors)
    if warnings:
        lines.append(f"{len(warnings)} warning(s):")
        lines.extend(f"  - {w}" for w in warnings)
    return lines


def _validate_project_config(
    config: Path,
    toolchain_bindings: Path | None,
) -> tuple[bool, dict[str, object], str]:
    """Validate a project config's targets/bundles/profiles/baseline block."""
    try:
        parsed = _load_project_targets_config(config)
    except click.UsageError as exc:
        # A mapping is read as a project config, since that is the one
        # shape with no self-describing tag. Say so when the read fails:
        # the likeliest cause is a document of another kind that lost its
        # discriminating shape (a use-case manifest whose entries stopped
        # being a list), and a bare "unknown key" message would send the
        # user looking for a typo instead.
        raise click.UsageError(
            f"{exc.format_message()}\n"
            f"({config} was read as a project config — a YAML mapping with "
            "no schema: tag. A use-case manifest is a YAML list; a build "
            "output is a directory or a build-output.json.)"
        ) from exc
    report = validate_project_targets(parsed)

    if toolchain_bindings is not None:
        try:
            bindings_file = load_bindings_file(toolchain_bindings)
        except BindingsFileError as exc:
            raise click.UsageError(str(exc)) from exc
        report.errors.extend(
            check_profile_bindings_resolve(parsed.profiles, bindings_file)
        )
        report.errors.extend(
            check_profile_toolchain_constraints(parsed.profiles, bindings_file)
        )

    text = "\n".join(_report_lines(f"project validation: {config}", report))
    return report.ok, report.to_dict(), text


def _validate_build_output(directory: Path) -> tuple[bool, dict[str, object], str]:
    """Validate a build output: a directory, or a manifest under any name."""
    try:
        report = validate_build_output(directory)
    except (FileNotFoundError, ValueError) as exc:
        raise click.UsageError(str(exc)) from exc

    text = "\n".join(_report_lines(f"build-output validation: {directory}", report))
    return report.ok, report.to_dict(), text


def _validate_use_case_manifest(manifest: Path) -> tuple[bool, dict[str, object], str]:
    """Validate an impact-use-cases.yaml manifest's own structure."""
    from .workflows.compare.use_case_attribution import (
        UseCaseAttributionError,
        read_use_case_manifest,
    )

    try:
        definitions = read_use_case_manifest(manifest)
    except UseCaseAttributionError as exc:
        # The typed read catches OSError beside the manifest error (Codex
        # review, fresh evidence): Click's exists=True only guarantees the path
        # was there at argument parsing time, so an unhandled read error here
        # would exit 1 with a bare traceback instead of the usage-error path.
        raise click.UsageError(str(exc)) from exc

    payload = {
        "manifest": str(manifest),
        "ok": True,
        "use_case_count": len(definitions),
    }
    text = "\n".join(
        [
            f"use-case manifest validation: {manifest}",
            f"OK — {len(definitions)} use case(s), structurally well-formed.",
        ]
    )
    return True, payload, text


def _validate_empty_document(
    path: Path,
    toolchain_bindings: Path | None,
) -> tuple[bool, dict[str, object], str]:
    """An empty document — validated under every reading, not assigned to one.

    YAML cannot distinguish an empty mapping from an empty list, and both
    superseded commands accepted one: an ``.abicheck.yml`` declaring no
    targets (whose config validation still has warnings worth printing) and
    a manifest declaring zero use cases. So the config validation actually
    runs and the other readings are stated beside it; picking one silently
    would lose whichever the caller meant.
    """
    ok, payload, text = _validate_project_config(path, toolchain_bindings)
    payload = {**payload, "kind": "empty-document", "use_case_count": 0}
    text = "\n".join(
        [
            text,
            "Note: this document is empty, so it is also a vacuously valid "
            "use-case manifest (0 use cases).",
        ]
    )
    return ok, payload, text


def _load_project_targets_config(config: Path) -> ProjectTargetsConfig:
    import yaml

    try:
        raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise click.UsageError(f"cannot read {config}: {exc}") from exc
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise click.UsageError(f"{config} must contain a YAML mapping.")

    try:
        return ProjectTargetsConfig.from_dict(raw)
    except ValueError as exc:
        raise click.UsageError(str(exc)) from exc


# --------------------------------------------------------------------------
# project plan  (was: run-plan generate)
# --------------------------------------------------------------------------


def _parse_build_output_specs(
    specs: tuple[str, ...],
) -> dict[str, BuildOutput]:
    build_outputs: dict[str, BuildOutput] = {}
    for spec in specs:
        profile_id, sep, dir_str = spec.partition("=")
        if not sep or not profile_id or not dir_str:
            raise click.UsageError(f"--build-output must be PROFILE=DIR, got {spec!r}")
        if profile_id in build_outputs:
            raise click.UsageError(
                f"--build-output: profile {profile_id!r} was specified more than once"
            )
        try:
            build_output = load_build_output(dir_str)
        except (FileNotFoundError, ValueError) as exc:
            raise click.UsageError(f"--build-output {spec}: {exc}") from exc
        manifest_profile_id = build_output.profile.id
        if manifest_profile_id and manifest_profile_id != profile_id:
            # A stale or misnamed build-output directory passed under the
            # wrong PROFILE key would otherwise make generate_run_plan()
            # emit cells as if a build for a different ABI environment
            # covered this profile (Codex review). profile.id is optional/
            # defaulted like every build-output.json field, so an empty
            # (unset) id can't be verified and is allowed through -- only a
            # manifest that *does* declare a profile.id gets cross-checked.
            raise click.UsageError(
                f"--build-output {spec}: manifest declares profile.id "
                f"{manifest_profile_id!r}, which does not match {profile_id!r}"
            )
        build_outputs[profile_id] = build_output
    return build_outputs


@project_group.command("plan")
@click.argument(
    "config",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=".abicheck.yml",
)
@click.option(
    "--build-output",
    "build_output_specs",
    multiple=True,
    metavar="PROFILE=DIR",
    help=(
        "One contract profile's abicheck-build/ directory (containing "
        "build-output.json), as profile_id=path/to/dir. Repeatable — pass "
        "one per profile referenced by CONFIG's checks:."
    ),
)
@click.option(
    "--project",
    default="",
    help="Project identifier recorded in run-plan.json, e.g. owner/repo.",
)
@click.option(
    "--head-sha",
    default="",
    help="Candidate commit SHA recorded in run-plan.json.",
)
@click.option(
    "--toolchain-bindings",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help=(
        "Path to a trusted toolchain-bindings file (schema "
        "abicheck.toolchain-bindings/v1). Every declared "
        "profiles.<id>.compile.binding (and consumer_compile.binding) is "
        "checked against it (an unresolvable binding, or a resolved "
        "binding whose probed identity disagrees with a declared "
        "compiler_family/compiler_version/target, is a generation error, "
        "same severity as an unresolvable build-output target) -- "
        "identity probing only covers the profiles the generated plan "
        "actually resolves a check for, not every profile declared in "
        "CONFIG (unlike `project validate`, which checks every declared "
        "profile); each resolved cell's compile_gcc_path is "
        "populated from it. Omitting this flag skips the check entirely "
        "and leaves compile_gcc_path empty on every cell — backward "
        "compatible, matching `project validate --toolchain-bindings`."
    ),
)
@export_options(["json", "text"], default_format="json")
@verbose_option
def project_plan_cmd(
    config: Path,
    build_output_specs: tuple[str, ...],
    project: str,
    head_sha: str,
    toolchain_bindings: Path | None,
    exports: ExportSet,
    verbose: bool,
) -> None:
    """Generate run-plan.json from CONFIG's targets:/bundles:/profiles: block.

    CONFIG's optional ``aggregate: gate:`` block (CLI cleanup phase two, PR 2
    follow-up) is stamped onto the generated ``run-plan.json``'s own ``gate``
    block, exactly as a hand-authored ``aggregate --manifest``'s own ``gate``
    block would be -- so ``abicheck aggregate --manifest run-plan.json``
    applies the same policy either way. This replaces the former
    ``--gate-missing-required``/``--gate-unexpected-target`` flags (removed,
    no CLI alias): the policy is durable project configuration, not
    something to re-type on every invocation. Omitting ``aggregate:`` (or
    either of its ``gate:`` sub-keys) leaves the field unset on the plan, and
    ``aggregate``'s own hard-coded defaults (``missing_required: fail``,
    ``unexpected_target: include``) apply, unchanged from before this block
    existed.

    CONFIG defaults to ``.abicheck.yml``. For every ``checks[]`` entry (per
    target or per bundle), resolves which ``(target, profile)`` cells
    actually apply: an explicit ``checks[].profiles:`` selector must resolve
    against that profile's ``--build-output``, or it's an error; an implicit
    "every contract profile" sweep silently skips a profile that doesn't
    build the target (never a blind cross-product). Each
    resolved cell's ``check_id`` is
    ``target@profile#baseline_channel@requested_depth``.

    With ``--toolchain-bindings``, each resolved cell's profile
    ``compile.binding`` (if declared; ``consumer_compile.binding`` is
    resolved independently the same way) additionally resolves into that
    cell's ``compile_gcc_path`` — an unresolvable declared binding is a
    generation error, the same severity as an unresolvable build-output
    target. Any declared ``compiler_family``/``compiler_version``/``target``
    is also checked against the resolved binding's real identity (G34 Phase
    A) — a mismatch here is exactly as much a generation error as an
    unresolvable binding, since a run-plan that silently emits the wrong
    compiler's path is worse than one that fails to generate at all. This
    identity probing only covers the profiles the generated plan actually
    resolves a check for, not every profile declared in CONFIG — unlike
    ``project validate``, which checks every declared profile regardless of
    whether the current ``--build-output`` set resolves a check for it.
    Every cell's profile ``compile`` overlay
    (``standard``/``stdlib``/``target``/``abi_macros``/``args``) is always
    composed into ``compile_gcc_options`` regardless of
    ``--toolchain-bindings`` (P1 toolchain-profile audit).

    A plan that resolves to **no** checks is answered by what CONFIG
    declared, not by a bypass flag (plan slice 7r retired ``--allow-empty``,
    no alias). CONFIG declaring no ``checks[]`` at all -- a project
    bootstrapping ``.abicheck.yml`` -- produces an *explained skipped plan*:
    exit 0, with the run-plan's own ``skipped`` block (schema
    ``abicheck.run-plan/v3``) recording the reason, the declared-check count
    it rests on, and a pointer to ``abicheck project validate CONFIG`` for
    the config's own well-formedness. CONFIG declaring ``checks[]`` that
    resolve to nothing is the opposite case -- every downstream matrix and
    aggregate step silently skipped while the workflow reports success --
    and is a hard error with no way to accept it, which is the capability
    ``--allow-empty`` used to provide.

    \b
    Exit codes:
      0   Generated with no coverage-gap errors (warnings may still exist),
          and at least one check resolved -- or none were declared, which is
          an explained skipped plan.
      1   A required/explicit check could not be resolved against the
          supplied --build-output directories, (with --toolchain-bindings) a
          declared profiles.<id>.compile.binding does not resolve against
          it or its probed identity disagrees with the declared
          compiler_family/compiler_version/target, or CONFIG declared
          checks[] that resolved to zero cells.
      64  Usage error (CONFIG, a --build-output value, or
          --toolchain-bindings is unreadable, or CONFIG fails
          project validation).
    """
    _setup_verbosity(verbose)

    parsed = _load_project_targets_config(config)

    validation = validate_project_targets(parsed)
    if not validation.ok:
        details = "; ".join(validation.errors)
        raise click.UsageError(
            "cannot generate a run-plan from an invalid project config "
            f"({len(validation.errors)} error(s)): {details} — run "
            f"`abicheck project validate {config}` for the full report."
        )

    build_outputs = _parse_build_output_specs(build_output_specs)

    resolved_bindings: dict[str, str] | None = None
    bindings_file_for_identity: BindingsFile | None = None
    binding_errors: list[str] = []
    if toolchain_bindings is not None:
        try:
            bindings_file = load_bindings_file(toolchain_bindings)
        except BindingsFileError as exc:
            raise click.UsageError(str(exc)) from exc
        resolved_bindings = bindings_file.bindings
        bindings_file_for_identity = bindings_file
        binding_errors = check_profile_bindings_resolve(parsed.profiles, bindings_file)

    plan, report = generate_run_plan(
        parsed,
        build_outputs,
        project=project,
        head_sha=head_sha,
        resolved_bindings=resolved_bindings,
        gate_missing_required=(
            parsed.aggregate_gate.missing_required if parsed.aggregate_gate else None
        ),
        gate_unexpected_target=(
            parsed.aggregate_gate.unexpected_target if parsed.aggregate_gate else None
        ),
    )

    if bindings_file_for_identity is not None:
        # Probe only profiles the generated plan actually resolved a check
        # for, not every profile declared in the config. A bindings file may
        # legitimately be shared across runners (e.g. one committed file
        # naming both a Linux and a macOS toolchain), and an unselected or
        # non-contract profile's binding can name a platform-specific
        # executable that simply doesn't exist on the current host. Probing
        # it anyway would abort an otherwise-valid plan over a profile the
        # plan never uses (Codex review, fresh evidence: an unused macOS
        # profile aborted a Linux-only plan on ubuntu-latest CI). `project
        # validate` intentionally keeps checking every declared profile,
        # since it validates the *config*, not one runner's resolved plan.
        used_profile_ids = {c.profile_id for c in plan.checks if c.profile_id}
        used_profiles = {
            profile_id: profile
            for profile_id, profile in parsed.profiles.items()
            if profile_id in used_profile_ids
        }
        binding_errors.extend(
            check_profile_toolchain_constraints(
                used_profiles, bindings_file_for_identity
            )
        )

    report.errors.extend(binding_errors)

    for e in report.errors:
        click.echo(f"error: {e}", err=True)
    for w in report.warnings:
        click.echo(f"warning: {w}", err=True)

    def _render_plan(fmt: str) -> str:
        if fmt == "json":
            return json.dumps(plan.to_dict(), indent=2)
        lines = [f"run-plan: {len(plan.checks)} check(s)"]
        if plan.skipped is not None:
            lines.append(
                f"  skipped ({plan.skipped.reason}): {plan.skipped.explanation}"
            )
        lines.extend(
            f"  - {c.check_id} (required={c.required}, gate_mode={c.gate_mode})"
            for c in plan.checks
        )
        return "\n".join(lines)

    emit_export_set(exports, _render_plan)

    sys.exit(0 if report.ok else 1)


# --------------------------------------------------------------------------
# project history  (ADR-066 S1: offline longitudinal compatibility history)
# --------------------------------------------------------------------------


@project_group.command("history")
@click.argument(
    "snapshots",
    nargs=-1,
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
@history_label_option
@policy_option
@export_options(["json", "text", "html"], default_format="json")
@verbose_option
def project_history_cmd(
    snapshots: tuple[Path, ...],
    versions: tuple[str, ...],
    policy: str,
    policy_file_path: Path | None,
    exports: ExportSet,
    verbose: bool,
) -> None:
    """Derive per-API lifecycle events from an ordered chain of SNAPSHOTS
    (offline longitudinal compatibility history).

    SNAPSHOTS are two or more stored ``AbiSnapshot`` files (any format
    ``compare``/``dump --dump-manifest`` write, including the compressed
    storage envelope), given **oldest first — this order IS the
    release order** (history never infers or reorders from
    version labels or file timestamps).

    abicheck composes its existing pairwise ``compare()`` engine across each
    adjacent pair in the chain (never a second, independently-invented N-way
    diff) and derives, per function/variable/type entity: ``first_observed``
    (present in the very first supplied snapshot — its true introduction
    point may predate this history, unlike a proven ``introduced``),
    ``introduced``, ``deprecated``, ``removed``, and ``reintroduced`` events.
    A ``removed`` event carries ``evidence_uncertain: true``
    when the backing comparison's own evidence confidence was not HIGH — a
    coarse proxy that this snapshot's evidence may not have been complete
    enough to prove absence, not a claim that it was.

    Each ``pairwise[]`` entry also carries ``evolution_counts`` (how many of
    that pair's own findings are ``introduced``/``resolved``/``persistent``/
    ``not_evaluated`` relative to the *previous* pair in this same chain)
    and ``resolved`` (the
    findings that were present in the previous pair's diff but no longer
    appear in this one). The first pair in a chain has no earlier comparison
    to classify against, so its own findings read ``not_evaluated``.

    ``--policy`` takes what ``compare --policy`` takes, and every pairwise
    comparison runs under it. A policy document's ``versioning:`` block also
    populates ``deprecation_compliance``: each removal is checked against its
    ``deprecation_window``. Without one, that list stays empty.

    The report's ``coverage.gaps`` section flags a suspected missing
    intermediate release: two adjacent, SemVer-parseable labels that are not
    consecutive under the ordinary major/minor/patch increment rule. A
    non-SemVer label pair reports no gap verdict at all (there is no
    project-declared version scheme yet to check against).

    Limitation: entity correspondence uses each finding's own
    resolved identity as-is, without signature-based overload
    disambiguation — a function
    whose signature changes is conservatively read as removed+introduced
    rather than asserted as one continuous, changed declaration.

    \b
    Exit codes:
      0   History generated (lifecycle events and coverage are reported
          facts, not a pass/fail gate — this command never
          decides acceptance, only observes).
      16  Two adjacent snapshots are not comparable: they were extracted
          under different macros, compilers or header sets, as `compare`
          reports the same pair. No history is written; re-dump them alike.
      64  Usage error (fewer than one snapshot, a snapshot fails to load, or
          --label was given a different number of times than SNAPSHOTS).
    """
    _setup_verbosity(verbose)

    from .frontends.cli.options.params import _load_suppression_and_policy

    _, policy_file = _load_suppression_and_policy(None, policy_file_path)
    try:
        result = run_history_request(
            [str(p) for p in snapshots],
            versions=list(versions) if versions else None,
            policy=policy,
            policy_file=policy_file,
        )
    except HistoryError as exc:
        raise click.UsageError(str(exc)) from exc
    except (UnusableInputError, OSError, ValueError) as exc:
        raise click.UsageError(f"cannot load snapshot: {exc}") from exc
    except HistoryNotComparableError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(resolve_compare_not_comparable_exit_decision().code)

    def _render_history(fmt: str) -> str:
        if fmt == "json":
            return json.dumps(result.to_dict(), indent=2)
        if fmt == "html":
            from .report.render_history_html import render_history_html

            return render_history_html(result.to_dict())
        lines = [
            f"longitudinal history: {result.library} "
            f"({len(result.entries)} snapshot(s))"
        ]
        lines.append("")
        lines.append("entries:")
        lines.extend(f"  - {e.version} ({e.path})" for e in result.entries)
        lines.append("")
        lines.append(f"events ({len(result.events)}):")
        lines.extend(
            f"  - {e.version}: {e.event} {e.entity_kind} {e.display_name}"
            + (" [evidence uncertain]" if e.evidence_uncertain else "")
            for e in result.events
        )
        if result.gaps:
            lines.append("")
            lines.append(f"coverage gaps ({len(result.gaps)}):")
            lines.extend(
                f"  - {g.from_version} -> {g.to_version}: {g.detail}"
                for g in result.gaps
            )
        return "\n".join(lines)

    emit_export_set(exports, _render_history)

    sys.exit(0)


# ADR-062 A1.6: defined in frontends/cli/ (this module is near its line cap),
# attached here so that module needs no import back into the CLI cycle.
project_group.add_command(capture_variants_cmd)
project_group.add_command(pack_baselines_cmd)
project_group.add_command(capture_baselines_cmd)
project_group.add_command(prepare_frontends_cmd)
