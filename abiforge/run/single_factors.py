"""Run individual C++ type edits and compiler option changes on Linux x86-64."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import subprocess
import tempfile
from collections.abc import Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.checkers.abicheck import (
    CHECKER,
    snapshot,
    snapshot_input_digest,
    try_profile_snapshot,
)
from abiforge.model.aggregate_designators import (
    HEADS as DESIGNATOR_HEADS,
    MIN_EDITION as DESIGNATOR_EDITION,
)
from abiforge.model.annotation_blocks import (
    HEADS as ANNOTATION_BLOCK_HEADS,
    MIN_EDITION as ANNOTATION_BLOCK_EDITION,
)
from abiforge.model.asm_declaration import HEAD as ASM_HEAD, MIN_EDITION as ASM_EDITION
from abiforge.model.builtin_floating_literal import (
    HEADS as BUILTIN_FLOATING_HEADS,
    MIN_EDITION as BUILTIN_FLOATING_EDITION,
)
from abiforge.model.character_literal_values import (
    EXTENDED_EDITION as CHARACTER_ESCAPE_EDITION,
    EXTENDED_HEADS as CHARACTER_ESCAPE_HEADS,
    HEAD as CHARACTER_HEAD,
    MIN_EDITION as CHARACTER_EDITION,
)
from abiforge.model.class_property_sequences import (
    HEAD as CLASS_PROPERTY_SEQUENCE_HEAD,
    MIN_EDITION as CLASS_PROPERTY_SEQUENCE_EDITION,
)
from abiforge.model.compiler_inventory import optimizer_toggles, option_inventory
from abiforge.model.condition_declarations import (
    HEAD as CONDITION_DECLARATION_HEAD,
    MIN_EDITION as CONDITION_DECLARATION_EDITION,
)
from abiforge.model.conditional_explicit import (
    GRAMMAR_HEAD as CONDITIONAL_EXPLICIT_HEAD,
    MIN_EDITION as CONDITIONAL_EXPLICIT_EDITION,
)
from abiforge.model.conditional_string_escape import (
    HEADS as CONDITIONAL_STRING_HEADS,
    MIN_EDITION as CONDITIONAL_STRING_EDITION,
)
from abiforge.model.config import STANDARD_BY_NAME, STANDARDS
from abiforge.model.consumer_witnesses import (
    PROJECT_CONTROLS,
    parameter_client,
    probe_manifest,
)
from abiforge.model.contract_assertions import (
    HEADS as CONTRACT_ASSERTION_HEADS,
    MIN_EDITION as CONTRACT_ASSERTION_EDITION,
)
from abiforge.model.deleted_function_bodies import (
    HEADS as DELETED_BODY_HEADS,
    MIN_EDITION as DELETED_BODY_EDITION,
)
from abiforge.model.elaborated_enum_parameters import (
    EDITION as ELABORATED_ENUM_EDITION,
    HEAD as ELABORATED_ENUM_HEAD,
)
from abiforge.model.embed_resources import (
    HEADS as EMBED_HEADS,
    MIN_EDITION as EMBED_EDITION,
)
from abiforge.model.expansion_statements import (
    HEADS as EXPANSION_STATEMENT_HEADS,
    MIN_EDITION as EXPANSION_STATEMENT_EDITION,
)
from abiforge.model.floating_user_literal import (
    HEAD as FLOATING_USER_LITERAL_HEAD,
    MIN_EDITION as FLOATING_USER_LITERAL_EDITION,
)
from abiforge.model.fold_expanded_subsumption import LOGICAL_OPERATOR_HEAD
from abiforge.model.friend_type_lists import (
    HEADS as FRIEND_TYPE_LIST_HEADS,
    MIN_EDITION as FRIEND_TYPE_LIST_EDITION,
)
from abiforge.model.global_module_fragment import (
    HEAD as GLOBAL_MODULE_FRAGMENT_HEAD,
    MIN_EDITION as GLOBAL_MODULE_FRAGMENT_EDITION,
)
from abiforge.model.keyword_identifiers import (
    HEAD as KEYWORD_HEAD,
    MIN_EDITION as KEYWORD_EDITION,
)
from abiforge.model.labels import HEADS as LABEL_HEADS, MIN_EDITION as LABEL_EDITION
from abiforge.model.lambda_static import (
    HEADS as LAMBDA_STATIC_HEADS,
    MIN_EDITION as LAMBDA_STATIC_EDITION,
)
from abiforge.model.line_markers import (
    GRAMMAR_HEAD as LINE_MARKER_HEAD,
    MIN_EDITION as LINE_MARKER_EDITION,
)
from abiforge.model.module_declaration import (
    HEADS as MODULE_DECLARATION_HEADS,
    MIN_EDITION as MODULE_DECLARATION_EDITION,
)
from abiforge.model.module_exports import (
    HEAD as MODULE_EXPORT_HEAD,
    MIN_EDITION as MODULE_EXPORT_EDITION,
)
from abiforge.model.module_line_directives import (
    HEADS as MODULE_LINE_DIRECTIVE_HEADS,
    MIN_EDITION as MODULE_LINE_DIRECTIVE_EDITION,
)
from abiforge.model.module_names import (
    HEADS as MODULE_NAME_HEADS,
    MIN_EDITION as MODULE_NAME_EDITION,
)
from abiforge.model.module_partitions import (
    HEAD as MODULE_PARTITION_HEAD,
    MIN_EDITION as MODULE_PARTITION_EDITION,
)
from abiforge.model.module_reexports import (
    HEAD as MODULE_REEXPORT_HEAD,
    MIN_EDITION as MODULE_REEXPORT_EDITION,
)
from abiforge.model.named_unicode import (
    HEADS as NAMED_UNICODE_HEADS,
    MIN_EDITION as NAMED_UNICODE_EDITION,
)
from abiforge.model.namespaced_module_exports import (
    HEADS as NAMESPACED_MODULE_HEADS,
    MIN_EDITION as NAMESPACED_MODULE_EDITION,
)
from abiforge.model.pack_indexing import (
    EDITION as PACK_INDEX_EDITION,
    EXPRESSION_GRAMMAR_HEAD,
    GRAMMAR_HEAD as PACK_INDEX_HEAD,
)
from abiforge.model.pp_global_module_fragment import (
    HEAD as PP_GLOBAL_MODULE_FRAGMENT_HEAD,
    MIN_EDITION as PP_GLOBAL_MODULE_FRAGMENT_EDITION,
)
from abiforge.model.pp_import import (
    HEAD as PP_IMPORT_HEAD,
    MIN_EDITION as PP_IMPORT_EDITION,
)
from abiforge.model.pp_private_module_fragment import (
    HEADS as PP_PRIVATE_MODULE_FRAGMENT_HEADS,
    MIN_EDITION as PP_PRIVATE_MODULE_FRAGMENT_EDITION,
)
from abiforge.model.preprocessing_operator import (
    HEAD as PREPROCESSING_OPERATOR_HEAD,
    MIN_EDITION as PREPROCESSING_OPERATOR_EDITION,
)
from abiforge.model.private_module_fragment import (
    HEAD as PRIVATE_MODULE_FRAGMENT_HEAD,
    MIN_EDITION as PRIVATE_MODULE_FRAGMENT_EDITION,
)
from abiforge.model.reflected_member_pointers import (
    HEADS as REFLECTED_MEMBER_POINTER_HEADS,
    MIN_EDITION as REFLECTED_MEMBER_POINTER_EDITION,
)
from abiforge.model.single_factor_reduction import (
    COLOR_ALIASES,
    FORMATTING,
    header_candidates,
    option_decisions,
    reduction_receipt,
)
from abiforge.model.single_factors import (
    HEADERS,
    OPTIONS,
    PARAMETERS,
    TYPES,
    applies_in,
)
from abiforge.model.size_suffix import (
    HEAD as SIZE_SUFFIX_HEAD,
    MIN_EDITION as SIZE_SUFFIX_EDITION,
)
from abiforge.model.static_assert_messages import (
    HEAD as STATIC_ASSERT_MESSAGE_HEAD,
    MIN_EDITION as STATIC_ASSERT_MESSAGE_EDITION,
)
from abiforge.model.string_literal_arrays import (
    HEADS as STRING_LITERAL_HEADS,
    MIN_EDITION as STRING_LITERAL_EDITION,
)
from abiforge.model.structured_bindings import (
    HEADS as STRUCTURED_BINDING_HEADS,
    MIN_EDITION as STRUCTURED_BINDING_EDITION,
)
from abiforge.model.template_argument_names import (
    HEAD as TEMPLATE_ARGUMENT_NAME_HEAD,
    MIN_EDITION as TEMPLATE_ARGUMENT_NAME_EDITION,
)
from abiforge.model.three_way_comparison import (
    HEADS as THREE_WAY_HEADS,
    MIN_EDITION as THREE_WAY_EDITION,
)
from abiforge.model.type_template_defaults import (
    HEADS as TYPE_TEMPLATE_DEFAULT_HEADS,
    MIN_EDITION as TYPE_TEMPLATE_DEFAULT_EDITION,
)
from abiforge.model.unicode_identifiers import (
    HEADS as UNICODE_IDENTIFIER_HEADS,
    MIN_EDITION as UNICODE_IDENTIFIER_EDITION,
)
from abiforge.model.using_enum import DECLARATION, DECLARATOR, MIN_EDITION
from abiforge.model.variable_concept_template_defaults import (
    HEADS as VARIABLE_CONCEPT_TEMPLATE_HEADS,
    MIN_EDITION as VARIABLE_CONCEPT_TEMPLATE_EDITION,
)
from abiforge.run.grammar_evidence import describe_evidence, read_evidence

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

MAP = (
    Path(__file__).resolve().parents[2]
    / "research/standard-space/single-factors/grammar.csv"
)
DRAFT = {
    "c++11": "n3337",
    "c++14": "n4140",
    "c++17": "n4659",
    "c++20": "n4861",
    "c++23": "n4950",
    "c++26": "n5050",
}


def grammar_inventory(*, include_evidence: bool = False):
    """Inventory registered single-factor witnesses against each Annex A."""
    with MAP.open() as file:
        productions = tuple(csv.DictReader(file))
    evidence = read_evidence(MAP.parent, set(DRAFT)) if include_evidence else None
    editions = {}
    for edition in STANDARDS:
        if edition.lang != "c++":
            continue
        draft = DRAFT.get(edition.name)
        if draft is None:
            editions[edition.name] = {"draft": None, "status": "unindexed"}
            continue
        heads = {row["production"] for row in productions if row[draft] == "1"}
        registered = {
            edit.grammar
            for edit in (*PARAMETERS, *HEADERS)
            if applies_in(edit, edition.year)
        }
        if edition.name == PACK_INDEX_EDITION:
            registered.update((PACK_INDEX_HEAD, EXPRESSION_GRAMMAR_HEAD))
        if edition.year >= LINE_MARKER_EDITION:
            registered.add(LINE_MARKER_HEAD)
        if edition.year >= CONDITIONAL_EXPLICIT_EDITION:
            registered.add(CONDITIONAL_EXPLICIT_HEAD)
        if edition.year >= DESIGNATOR_EDITION:
            registered.update(DESIGNATOR_HEADS)
        if edition.year >= ASM_EDITION:
            registered.add(ASM_HEAD)
        if edition.year >= BUILTIN_FLOATING_EDITION:
            registered.update(BUILTIN_FLOATING_HEADS)
        if edition.year >= STRING_LITERAL_EDITION:
            registered.update(STRING_LITERAL_HEADS)
        if edition.year >= CONDITIONAL_STRING_EDITION:
            registered.update(CONDITIONAL_STRING_HEADS)
        if edition.year >= EMBED_EDITION:
            registered.update(EMBED_HEADS)
        if edition.year >= DELETED_BODY_EDITION:
            registered.update(DELETED_BODY_HEADS)
        if edition.year >= STATIC_ASSERT_MESSAGE_EDITION:
            registered.add(STATIC_ASSERT_MESSAGE_HEAD)
        if edition.year >= CLASS_PROPERTY_SEQUENCE_EDITION:
            registered.add(CLASS_PROPERTY_SEQUENCE_HEAD)
        if edition.year >= STRUCTURED_BINDING_EDITION:
            registered.update(STRUCTURED_BINDING_HEADS)
        if edition.year >= CONDITION_DECLARATION_EDITION:
            registered.add(CONDITION_DECLARATION_HEAD)
        if edition.year >= FRIEND_TYPE_LIST_EDITION:
            registered.update(FRIEND_TYPE_LIST_HEADS)
        if edition.year >= TEMPLATE_ARGUMENT_NAME_EDITION:
            registered.add(TEMPLATE_ARGUMENT_NAME_HEAD)
        if edition.year >= TYPE_TEMPLATE_DEFAULT_EDITION:
            registered.update(TYPE_TEMPLATE_DEFAULT_HEADS)
        if edition.year >= VARIABLE_CONCEPT_TEMPLATE_EDITION:
            registered.update(VARIABLE_CONCEPT_TEMPLATE_HEADS)
        if edition.year >= REFLECTED_MEMBER_POINTER_EDITION:
            registered.update(REFLECTED_MEMBER_POINTER_HEADS)
        if edition.year >= CONTRACT_ASSERTION_EDITION:
            registered.update(CONTRACT_ASSERTION_HEADS)
        if edition.year >= EXPANSION_STATEMENT_EDITION:
            registered.update(EXPANSION_STATEMENT_HEADS)
        if edition.year >= ANNOTATION_BLOCK_EDITION:
            registered.update(ANNOTATION_BLOCK_HEADS)
        if edition.year >= CHARACTER_EDITION:
            registered.add(CHARACTER_HEAD)
        if edition.year >= CHARACTER_ESCAPE_EDITION:
            registered.update(CHARACTER_ESCAPE_HEADS)
        if edition.year == ELABORATED_ENUM_EDITION:
            registered.add(ELABORATED_ENUM_HEAD)
        if edition.year >= PREPROCESSING_OPERATOR_EDITION:
            registered.add(PREPROCESSING_OPERATOR_HEAD)
        if edition.year >= SIZE_SUFFIX_EDITION:
            registered.add(SIZE_SUFFIX_HEAD)
        if edition.year >= LABEL_EDITION:
            registered.update(LABEL_HEADS)
        if edition.year >= MODULE_EXPORT_EDITION:
            registered.add(MODULE_EXPORT_HEAD)
        if edition.year >= MODULE_LINE_DIRECTIVE_EDITION:
            registered.update(MODULE_LINE_DIRECTIVE_HEADS)
        if edition.year >= MODULE_NAME_EDITION:
            registered.update(MODULE_NAME_HEADS)
        if edition.year >= MODULE_REEXPORT_EDITION:
            registered.add(MODULE_REEXPORT_HEAD)
        if edition.year >= PP_IMPORT_EDITION:
            registered.add(PP_IMPORT_HEAD)
        if edition.year >= MODULE_PARTITION_EDITION:
            registered.add(MODULE_PARTITION_HEAD)
        if edition.year >= GLOBAL_MODULE_FRAGMENT_EDITION:
            registered.add(GLOBAL_MODULE_FRAGMENT_HEAD)
        if edition.year >= PP_GLOBAL_MODULE_FRAGMENT_EDITION:
            registered.add(PP_GLOBAL_MODULE_FRAGMENT_HEAD)
        if edition.year >= PRIVATE_MODULE_FRAGMENT_EDITION:
            registered.add(PRIVATE_MODULE_FRAGMENT_HEAD)
        if edition.year >= PP_PRIVATE_MODULE_FRAGMENT_EDITION:
            registered.update(PP_PRIVATE_MODULE_FRAGMENT_HEADS)
        if edition.year >= MODULE_DECLARATION_EDITION:
            registered.update(MODULE_DECLARATION_HEADS)
        if edition.year >= NAMESPACED_MODULE_EDITION:
            registered.update(NAMESPACED_MODULE_HEADS)
        if edition.year >= KEYWORD_EDITION:
            registered.add(KEYWORD_HEAD)
        if edition.year >= UNICODE_IDENTIFIER_EDITION:
            registered.update(UNICODE_IDENTIFIER_HEADS)
        if edition.year >= FLOATING_USER_LITERAL_EDITION:
            registered.add(FLOATING_USER_LITERAL_HEAD)
        if edition.year >= THREE_WAY_EDITION:
            registered.update(THREE_WAY_HEADS)
        if edition.year >= 2020:
            registered.add(LOGICAL_OPERATOR_HEAD)
        if edition.year >= NAMED_UNICODE_EDITION:
            registered.update(NAMED_UNICODE_HEADS)
        if edition.year >= LAMBDA_STATIC_EDITION:
            registered.update(LAMBDA_STATIC_HEADS)
        if edition.year >= MIN_EDITION:
            registered.add(DECLARATION)
        if edition.year >= 2023:
            registered.add(DECLARATOR)
        if unexpected := registered - heads:
            raise ValueError(
                f"{edition.name}: unknown grammar heads {sorted(unexpected)}"
            )
        editions[edition.name] = dict(
            draft=draft,
            status="indexed",
            heads=len(heads),
            registered=len(registered),
            missing=sorted(heads - registered),
        )
        if evidence is not None:
            editions[edition.name].update(
                describe_evidence(
                    edition.name, heads, registered, evidence[edition.name]
                )
            )
    return editions


def run(
    args: Sequence[str | Path],
    cwd: str | Path | None,
    source: str | None = None,
    *,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=cwd,
        input=source,
        capture_output=True,
        text=True,
        check=check,
        env={**os.environ, "LC_ALL": "C"},
        timeout=60,
    )


def inspect(
    library: Path,
    header: Path,
    backend: str,
    flags: Sequence[str],
    *,
    castxml_compiler: str | None = None,
    clang_compiler: str | None = None,
) -> AbiSnapshot:
    return snapshot(
        library,
        [header],
        version="1",
        is_cxx=True,
        backend=backend,
        compiler=castxml_compiler if backend == "castxml" else clang_compiler,
        gcc_options=" ".join(flags),
    )


def answer(old, new):
    judgement = CHECKER.judge(old, new)
    verdict, findings = judgement.verdict, judgement.findings
    return {
        "verdict": verdict,
        "findings": sorted({(f.kind, f.symbol) for f in findings}),
    }


def write_probe_manifest(path, edit, standard, *, extra_includes=()):
    manifest = probe_manifest(
        edit, path.parent.resolve(), standard=standard, extra_includes=extra_includes
    )
    path.write_text(json.dumps(manifest, indent=2) + "\n")


def parameter_campaign(root, cc, std, backend, *, edits=PARAMETERS):
    cache = {}

    def build(spelling):
        if spelling not in cache:
            path = root / f"type-{len(cache)}"
            path.mkdir()
            header = path / "api.hpp"
            header.write_text(TYPES + f"\nvoid probe({spelling});\n")
            library = path / "libprobe.so"
            flags = [f"-std={std}"]
            run(
                [cc, *flags, "-fPIC", "-shared", "-s", "-x", "c++", "-", "-o", library],
                path,
                f'#include "api.hpp"\nvoid probe({spelling}) {{}}',
            )
            client = '#include "api.hpp"\n' + parameter_client(spelling)
            run([cc, *flags, "-x", "c++", "-", "-c", "-o", "client.o"], path, client)
            imports = run(["nm", "-u", "client.o"], path).stdout.splitlines()
            (imported,) = (
                line.split()[-1]
                for line in imports
                if line.split()[-1].startswith("_Z5probe")
            )
            cache[spelling] = (
                path,
                client,
                inspect(library, header, backend, flags),
                imported,
            )
        return cache[spelling]

    rows = []
    for index, edit in enumerate(edits):
        if not applies_in(edit, STANDARD_BY_NAME[std].year):
            continue
        old, client, before, imported = build(edit.before)
        new, _, after, _ = build(edit.after)
        # Shared release directories can serve different frozen clients. Give
        # each edit its own manifest on both sides.
        filename = f"consumer-probes-{index}.json"
        for directory in {old, new}:
            write_probe_manifest(directory / filename, edit, std)
        run([cc, old / "client.o", "-L.", "-lprobe", "-o", "baseline"], old)
        api = run(
            [cc, f"-std={std}", "-x", "c++", "-", "-fsyntax-only"],
            new,
            client,
            check=False,
        )
        abi = run(
            [cc, old / "client.o", "-L.", "-lprobe", "-o", "upgrade"], new, check=False
        )
        if (
            (api.returncode == 0) != edit.compatible
            or (abi.returncode == 0) != edit.compatible
            or (abi.returncode and "undefined reference" not in abi.stderr)
        ):
            raise ValueError((edit, api.stderr, abi.stderr))
        result = answer(before, after)
        rows.append(
            dict(
                name=edit.name,
                grammar=edit.grammar,
                before=edit.before,
                after=edit.after,
                old_typed_client_compiles=not api.returncode,
                frozen_object_links=not abi.returncode,
                imported_symbol=imported,
                consumer_manifests=[
                    str((d / filename).relative_to(root)) for d in (old, new)
                ],
                attributed_break=any(
                    sym == imported
                    and kind
                    in {"FUNC_REMOVED", "FUNC_PARAMS_CHANGED", "CHAR8T_MIGRATION"}
                    for kind, sym in result["findings"]
                ),
                checker=result,
            )
        )
    return rows


def header_campaign(root, cc, std, backend, *, reference=False, edits=HEADERS):
    rows = []
    for edit in edits + (header_candidates() if reference else ()):
        if not applies_in(edit, STANDARD_BY_NAME[std].year):
            continue
        flags = [f"-std={std}"]
        if edit.include_files:
            includes = root / f"{edit.name}-includes"
            includes.mkdir()
            for name, source in edit.include_files:
                (includes / name).write_text(source)
            flags.append(f"-I{includes.resolve()}")
        snapshots = []
        for side, declarations in (("old", edit.before), ("new", edit.after)):
            path = root / f"{edit.name}-{side}"
            path.mkdir()
            header = path / "api.hpp"
            write_probe_manifest(
                path / "consumer-probes.json",
                edit,
                std,
                extra_includes=(includes.resolve(),) if edit.include_files else (),
            )
            header.write_text(declarations + '\nextern "C" int anchor();\n')
            lib = path / "libprobe.so"
            # Both variants have the same install name on Mach-O. The
            # default would bake in their different output directories.
            link_flags = (
                ("-install_name", f"@rpath/{lib.name}")
                if platform.system() == "Darwin"
                else ()
            )
            run(
                [
                    cc,
                    *flags,
                    "-shared",
                    "-fPIC",
                    *link_flags,
                    "-s",
                    "-x",
                    "c++",
                    "-",
                    "-o",
                    lib,
                ],
                path,
                '#include "api.hpp"\nint anchor(){return 0;}',
            )
            client = run(
                [cc, *flags, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
                path,
                '#include "api.hpp"\n' + edit.client,
                check=False,
            )
            if (client.returncode == 0) != (side == "old" or edit.compatible):
                raise ValueError((edit.name, side, client.stderr))
            if edit.name in PROJECT_CONTROLS:
                run(
                    [cc, *flags, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
                    path,
                    '#include "api.hpp"\n' + PROJECT_CONTROLS[edit.name],
                )
            snapshots.append(inspect(lib, header, backend, flags))
        rows.append(
            dict(
                name=edit.name,
                grammar=edit.grammar,
                old_client_compiles=edit.compatible,
                **(
                    {"preserving_client_compiles": True}
                    if edit.name in PROJECT_CONTROLS
                    else {}
                ),
                checker=answer(*snapshots),
            )
        )
    return rows


HEADER = """
enum E { one };
struct Row { char first; double number; E e; long double wide; wchar_t w; int bit:1; };
extern Row row;
extern "C" long observed(int);
"""
FACTS = """
static long facts(int i) {
    Row local{}; local.bit = -1;
    long v[] = {sizeof(Row), alignof(Row), __builtin_offsetof(Row,number),
      __builtin_offsetof(Row,e), sizeof(E), sizeof(wchar_t), sizeof(long double),
      char(-1)<0, local.bit};
    return v[i];
}
"""


def replay_key(library):
    """Compare every provider byte except this fixture's unobserved GNU build ID."""
    from io import BytesIO

    from elftools.elf.elffile import ELFFile

    data = bytearray(library.read_bytes())
    raw = hashlib.sha256(data).hexdigest()
    section = ELFFile(BytesIO(data)).get_section_by_name(".note.gnu.build-id")
    if section is not None:
        for note in section.iter_notes():
            if note["n_name"] == "GNU" and note["n_type"] == "NT_GNU_BUILD_ID":
                # The descriptor follows the 12-byte note header and padded name.
                start = note["n_offset"] + 12 + ((note["n_namesz"] + 3) // 4) * 4
                end = start + note["n_descsz"]
                if end > section["sh_offset"] + section["sh_size"]:
                    raise ValueError("build ID extends beyond its section")
                data[start:end] = bytes(note["n_descsz"])
    return raw, hashlib.sha256(data).hexdigest()


def option_campaign(
    root,
    cc,
    std,
    backend,
    *,
    clang=False,
    extra=None,
    candidates=(),
    excluded=(),
    reference=False,
    audit_snapshot_inputs=False,
):
    rows = []
    replay_cache = {}
    for n, flag in enumerate(
        f
        for f in dict.fromkeys([None, *OPTIONS, *(extra or {}), *candidates])
        if f not in excluded
    ):
        path = root / f"flag-{n}"
        path.mkdir()
        flags = [f"-std={std}"] + ([flag] if flag else [])
        if flag and clang:
            probe = run(
                [cc, *flags, "-Werror", "-x", "c++", "-fsyntax-only", "-"],
                path,
                "int x;",
                check=False,
            )
            if probe.returncode:
                rows.append(dict(flag=flag, unavailable=probe.stderr.strip()))
                continue
        header = path / "api.hpp"
        header.write_text(HEADER)
        lib = path / "libprobe.so"
        debug_lib = path / "libprobe.debug.so"
        built = run(
            [
                cc,
                *flags,
                "-shared",
                "-fPIC",
                "-g" if extra else "-s",
                *([f"-fdebug-prefix-map={path}=."] if extra else []),
                "-x",
                "c++",
                "-",
                "-o",
                debug_lib if extra else lib,
            ],
            path,
            '#include "api.hpp"\n'
            + FACTS
            + "\nRow row{}; long observed(int i){return facts(i);}",
            check=flag is None or flag in OPTIONS,
        )
        if built.returncode:
            rows.append(dict(flag=flag, unavailable=built.stderr.strip()))
            continue
        if extra:
            run(["objcopy", "--strip-all", debug_lib, lib], path)
        if flag is None:
            client = path / "client"
            run(
                [cc, *flags, "-x", "c++", "-", "-L.", "-lprobe", "-o", client],
                path,
                '#include "api.hpp"\nextern "C" int printf(const char*, ...);\n'
                'int main(){for(int i=0;i<9;++i)printf("%ld ",observed(i));}',
            )
        # This client and its loader environment are fixed within the campaign.
        # The provider reads only its own scalar/layout facts. Other campaign
        # inputs (header flags, DWARF) are still checked independently below.
        raw_digest, digest = replay_key(lib)
        cached = replay_cache.get(digest)
        replayed = reference or cached is None
        if replayed:
            values = list(
                map(
                    int,
                    run(
                        ["env", f"LD_LIBRARY_PATH={path}", client], path
                    ).stdout.split(),
                )
            )
            if cached is not None and cached[1] != values:
                raise ValueError(f"equivalent provider replays disagree for {flag}")
            replay_cache.setdefault(digest, (flag, values))
        else:
            values = cached[1]
        current, error = try_profile_snapshot(
            lib,
            [header],
            version="1",
            is_cxx=True,
            backend=backend,
            gcc_options=" ".join(flags),
        )
        if flag is None and error:
            raise ValueError(f"baseline snapshot failed: {error}")
        if flag is None:
            baseline, before = values, current
            if extra:
                debug_before = snapshot(
                    debug_lib,
                    [],
                    version="1",
                    is_cxx=True,
                    backend=backend,
                    gcc_options=None,
                )
        inputs = {}
        if audit_snapshot_inputs and current is not None:
            inputs["header_snapshot_sha256"] = snapshot_input_digest(current)
        dwarf = None
        if error and extra:
            debug_after, debug_error = try_profile_snapshot(
                debug_lib,
                [],
                version="1",
                is_cxx=True,
                backend=backend,
                gcc_options=None,
            )
            if audit_snapshot_inputs and debug_after is not None:
                inputs["dwarf_snapshot_sha256"] = snapshot_input_digest(debug_after)
            dwarf = (
                {"verdict": "UNAVAILABLE", "error": debug_error}
                if debug_error
                else answer(debug_before, debug_after)
            )
        changes = [
            i for i, (a, b) in enumerate(zip(baseline, values, strict=True)) if a != b
        ]
        # Clang 19 lowers long-double member alignment under -malign-double
        # on this target. GCC 14 leaves this witness unchanged.
        expected_change = OPTIONS.get(flag, False) or (
            clang and flag == "-malign-double"
        )
        if (flag is None or flag in OPTIONS) and bool(changes) != expected_change:
            raise ValueError((flag, baseline, values))
        rows.append(
            dict(
                flag=flag,
                observed=values,
                **inputs,
                provider_sha256=raw_digest,
                replay_sha256=digest,
                client_executed=replayed,
                representative_flag=replay_cache[digest][0],
                compiler_diagnostics=built.stderr.replace(str(path), "<build>").strip(),
                changed_indices=changes,
                dwarf_fallback=dwarf,
                checker={"verdict": "UNAVAILABLE", "error": error}
                if error
                else answer(before, current),
            )
        )
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--work-dir",
        type=Path,
        help="create a directory to retain generated releases and runnable consumer manifests",
    )
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--std", choices=DRAFT, default="c++20")
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument(
        "--inventory",
        action="store_true",
        help="write Annex A registration, indexed replays, reductions and gaps without compiling",
    )
    parser.add_argument(
        "--sweep-optimizers",
        action="store_true",
        help="also toggle each advertised GCC boolean optimizer option",
    )
    parser.add_argument(
        "--reference",
        action="store_true",
        help="execute the reviewed equivalent and irrelevant variants too",
    )
    parser.add_argument(
        "--audit-snapshot-inputs",
        action="store_true",
        help="record complete public snapshot digests for option comparisons",
    )
    args = parser.parse_args()
    if args.inventory:
        args.output.write_text(
            json.dumps(grammar_inventory(include_evidence=True), indent=2) + "\n"
        )
        return
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("the option witness requires Linux x86-64 LP64")
    inventory = option_inventory(args.cc)
    clang = "clang" in inventory["compiler"].lower()
    if args.sweep_optimizers and clang:
        parser.error("--sweep-optimizers requires GCC effective option reporting")
    extra = optimizer_toggles(args.cc, args.std) if args.sweep_optimizers else {}
    gcc_version = (
        None
        if clang
        else subprocess.check_output([args.cc, "-dumpfullversion"], text=True).strip()
    )
    decisions = option_decisions(gcc_version)
    candidates = () if clang else (*COLOR_ALIASES, *FORMATTING)
    if args.work_dir is not None:
        args.work_dir = args.work_dir.resolve()
        args.work_dir.mkdir(parents=True, exist_ok=False)
    with (
        nullcontext(args.work_dir)
        if args.work_dir is not None
        else tempfile.TemporaryDirectory()
    ) as tmp:
        params = parameter_campaign(Path(tmp), args.cc, args.std, args.backend)
        headers = header_campaign(
            Path(tmp), args.cc, args.std, args.backend, reference=args.reference
        )
        flags = option_campaign(
            Path(tmp),
            args.cc,
            args.std,
            args.backend,
            clang=clang,
            extra=extra,
            candidates=candidates,
            reference=args.reference,
            audit_snapshot_inputs=args.audit_snapshot_inputs,
            excluded=() if args.reference else tuple(rule.factor for rule in decisions),
        )
    with MAP.open() as file:
        productions = {
            r["production"]: []
            for r in csv.DictReader(file)
            if r[DRAFT[args.std]] == "1"
        }
    for row in params + headers:
        productions[row["grammar"]].append(row["name"])
    report = dict(
        inventory,
        standard=args.std,
        backend=args.backend,
        draft=DRAFT[args.std],
        grammar=productions,
        parameters=params,
        header_edits=headers,
        option_trials=flags,
        optimizer_toggles=extra,
        reduction=reduction_receipt(
            decisions, headers, flags, reduced=not args.reference
        ),
        option_observations=[
            "sizeof(Row)",
            "alignof(Row)",
            "offsetof(number)",
            "offsetof(e)",
            "sizeof(E)",
            "sizeof(wchar_t)",
            "sizeof(long double)",
            "char signed",
            "bit value",
        ],
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
