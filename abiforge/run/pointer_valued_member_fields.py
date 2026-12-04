"""Replay pointer-valued data-member parameters through equivalent spellings."""

from __future__ import annotations

import argparse
import json
import tempfile
from enum import Enum
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from abiforge.checkers.abicheck import CHECKER
from abiforge.run.member_pointer_base_adjustment import STANDARDS, observe_client
from abiforge.run.member_pointer_reference_aliases import Spelling
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import resolve_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

EXPORT = "read_slot"
ITEMS = """#pragma once
namespace first { struct Item { int marker; }; }
namespace second { struct Item { int marker; }; }
"""
OWNER_HEADER = (
    ITEMS
    + """\
namespace api { struct D { first::Item* left{}; second::Item* right{}; }; }
namespace peer { struct D { first::Item* left{}; second::Item* right{}; }; }
"""
)
DEPTH_HEADER = (
    ITEMS
    + """\
namespace api {
struct D {
  first::Item* left{}; second::Item* right{};
  first::Item** deep_left{}; second::Item** deep_right{};
};
}
"""
)


QUALIFICATION_HEADER = """#pragma once
namespace element { struct Item { int marker; }; }
namespace api {
struct D {
  element::Item* qual00{}; const element::Item* qual01{};
  element::Item* const qual10{}; const element::Item* const qual11{};
};
}
"""
CALLBACK_HEADER = (
    ITEMS
    + """\
namespace api {
struct D {
  int (*callback00)(first::Item){};
  int (*callback01)(second::Item){};
  int (*callback10)(first::Item) noexcept{};
  int (*callback11)(second::Item) noexcept{};
};
}
"""
)
NAMESPACED_CALLBACK_HEADER = """#pragma once
namespace first { struct Item { int marker; }; }
namespace published {
namespace first { struct Item { int marker; }; }
namespace api { struct D { int unused; }; }
}
namespace api {
struct D {
  int (*callback00)(::first::Item){};
  int (*callback01)(published::first::Item){};
  int (*callback10)(::first::Item) noexcept{};
  int (*callback11)(published::first::Item) noexcept{};
};
}
"""
CALLBACK_INITIALIZERS = """\
  ::api::D object{{
    [](::first::Item value) {{ return value.marker; }},
    []({other} value) {{ return value.marker; }},
    [](::first::Item value) noexcept {{ return value.marker; }},
    []({other} value) noexcept {{ return value.marker; }},
  }};
"""


class Variation(Enum):
    OWNER = OWNER_HEADER
    DEPTH = DEPTH_HEADER
    QUALIFICATION = QUALIFICATION_HEADER
    CALLBACK = CALLBACK_HEADER
    NAMESPACED_CALLBACK = NAMESPACED_CALLBACK_HEADER


class CallbackLookup(Enum):
    QUALIFIED = "qualified"
    NAMESPACE_ALIAS = "namespace-alias"
    USING_DECLARATION = "using-declaration"
    CHAINED_IMPORT = "chained-import"
    USING_DIRECTIVE = "using-directive"
    DIRECTIVE_ALIAS = "directive-alias"
    MULTIPLE_DIRECTIVES = "multiple-directives"
    TRANSITIVE_DIRECTIVE = "transitive-directive"
    MULTIPLE_TRANSITIVE_DIRECTIVES = "multiple-transitive-directives"
    RANKED_DIRECTIVES = "ranked-directives"
    RANKED_LEXICAL = "ranked-lexical"
    RANKED_TRANSITIVE = "ranked-transitive"
    QUALIFIED_DIRECTIVE = "qualified-directive"
    QUALIFIED_TRANSITIVE = "qualified-transitive"
    QUALIFIED_SHADOW = "qualified-shadow"
    CLASS_USING_ALIAS = "class-using-alias"
    CLASS_TYPEDEF = "class-typedef"
    NESTED_CLASS_ALIAS = "nested-class-alias"
    INHERITED_CLASS_ALIAS = "inherited-class-alias"
    TRANSITIVE_CLASS_ALIAS = "transitive-class-alias"
    BASE_USING_ALIAS = "base-using-alias"
    MULTIPLE_CLASS_BASES = "multiple-class-bases"
    NONVIRTUAL_CLASS_DIAMOND = "nonvirtual-class-diamond"
    VIRTUAL_CLASS_DIAMOND = "virtual-class-diamond"
    VIRTUAL_BASE_DOMINANCE = "virtual-base-dominance"
    INDIRECT_VIRTUAL_BASE_DOMINANCE = "indirect-virtual-base-dominance"
    CONTAINED_VIRTUAL_BASE_DOMINANCE = "contained-virtual-base-dominance"
    ALIASED_CLASS_BASE = "aliased-class-base"
    CHAINED_CLASS_BASE_ALIAS = "chained-class-base-alias"
    ALIASED_VIRTUAL_DOMINANCE = "aliased-virtual-dominance"

    @property
    def uses_directives(self) -> bool:
        return self in RANKED_CALLBACK_LOOKUPS or self in {
            CallbackLookup.USING_DIRECTIVE,
            CallbackLookup.DIRECTIVE_ALIAS,
            CallbackLookup.MULTIPLE_DIRECTIVES,
            CallbackLookup.TRANSITIVE_DIRECTIVE,
            CallbackLookup.MULTIPLE_TRANSITIVE_DIRECTIVES,
            CallbackLookup.QUALIFIED_DIRECTIVE,
            CallbackLookup.QUALIFIED_TRANSITIVE,
            CallbackLookup.QUALIFIED_SHADOW,
        }

    def declarations(self, namespace: str) -> tuple[str, str | None]:
        if self is CallbackLookup.NAMESPACE_ALIAS:
            return f"namespace selected = ::{namespace};\n", "selected::Item"
        if self is CallbackLookup.USING_DECLARATION:
            return f"using ::{namespace}::Item;\n", "Item"
        if self is CallbackLookup.CHAINED_IMPORT:
            return (
                f"namespace target = ::{namespace};\n"
                "namespace selected = target;\nusing selected::Item;\n",
                "Item",
            )
        if self is CallbackLookup.USING_DIRECTIVE:
            return f"using namespace ::{namespace};\n", "Item"
        if self is CallbackLookup.DIRECTIVE_ALIAS:
            return (
                f"namespace forwarded {{ namespace selected = ::{namespace}; }}\n"
                "using namespace forwarded;\n",
                "selected::Item",
            )
        if self in {
            CallbackLookup.MULTIPLE_DIRECTIVES,
            CallbackLookup.TRANSITIVE_DIRECTIVE,
            CallbackLookup.MULTIPLE_TRANSITIVE_DIRECTIVES,
        }:
            nominated = f"using namespace ::{namespace};\n"
            if self is not CallbackLookup.MULTIPLE_DIRECTIVES:
                nominated = (
                    f"namespace relay {{ {nominated}}}\nusing namespace relay;\n"
                )
            if self is not CallbackLookup.TRANSITIVE_DIRECTIVE:
                nominated = (
                    "namespace unrelated {}\nusing namespace unrelated;\n" + nominated
                )
            return nominated, "Item"
        if self is CallbackLookup.RANKED_DIRECTIVES:
            return (
                f"namespace nearest {{ namespace selected = ::{namespace}; }}\n"
                "using namespace ::farther;\nusing namespace nearest;\n",
                "selected::Item",
            )
        if self is CallbackLookup.RANKED_LEXICAL:
            return (
                f"namespace selected = ::{namespace};\nusing namespace ::farther;\n",
                "selected::Item",
            )
        if self is CallbackLookup.RANKED_TRANSITIVE:
            return (
                f"namespace relay {{ namespace nearest {{ namespace selected = ::{namespace}; }}\n"
                "using namespace nearest; }\n"
                "using namespace ::farther;\nusing namespace relay;\n",
                "selected::Item",
            )
        if self is CallbackLookup.QUALIFIED_DIRECTIVE:
            return (
                f"namespace selected {{ using namespace ::{namespace}; }}\n",
                "selected::Item",
            )
        if self is CallbackLookup.QUALIFIED_TRANSITIVE:
            return (
                f"namespace relay {{ using namespace ::{namespace}; }}\n"
                "namespace selected { using namespace relay; }\n",
                "::published::selected::Item",
            )
        if self is CallbackLookup.QUALIFIED_SHADOW:
            return (
                "namespace fallback { namespace entry = ::first; }\n"
                f"namespace relay {{ namespace entry = ::{namespace};\n"
                "using namespace fallback; }\n"
                "namespace selected { using namespace relay; }\n",
                "selected::entry::Item",
            )
        if self is CallbackLookup.CLASS_USING_ALIAS:
            return (
                f"struct Selected {{ using Item = ::{namespace}::Item; }};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.CLASS_TYPEDEF:
            return (
                f"struct Selected {{ typedef ::{namespace}::Item Item; }};\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.NESTED_CLASS_ALIAS:
            return (
                f"struct Selected {{ struct Nested {{ using Target = ::{namespace}::Item;\n"
                "using Item = Target; }; };\n",
                "Selected::Nested::Item",
            )
        if self is CallbackLookup.INHERITED_CLASS_ALIAS:
            return (
                f"struct Base {{ using Item = ::{namespace}::Item; }};\n"
                "struct Selected : Base {};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.TRANSITIVE_CLASS_ALIAS:
            return (
                f"namespace detail {{ struct Base {{ using Item = ::{namespace}::Item; }}; }}\n"
                "struct Relay : detail::Base {};\n"
                "struct Selected : ::published::Relay {};\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.BASE_USING_ALIAS:
            selected = "Base" if namespace == "first" else "Rival"
            return (
                "struct Base { using Item = ::first::Item; };\n"
                "struct Rival { using Item = ::published::first::Item; };\n"
                f"struct Selected : Rival, Base {{ using {selected}::Item; }};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.MULTIPLE_CLASS_BASES:
            return (
                f"struct Base {{ using Item = ::{namespace}::Item; }};\n"
                "struct Peer { struct Nested { using Item = int; }; };\n"
                "struct Selected : Peer, Base {};\n",
                "Selected::Item",
            )
        if self in {
            CallbackLookup.NONVIRTUAL_CLASS_DIAMOND,
            CallbackLookup.VIRTUAL_CLASS_DIAMOND,
        }:
            base = (
                "virtual Base"
                if self is CallbackLookup.VIRTUAL_CLASS_DIAMOND
                else "Base"
            )
            return (
                f"struct Base {{ using Item = ::{namespace}::Item; }};\n"
                f"struct Left : {base} {{}};\n"
                f"struct Right : {base} {{}};\n"
                "struct Selected : Left, Right {};\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.VIRTUAL_BASE_DOMINANCE:
            return (
                "struct Base { using Item = ::first::Item; };\n"
                f"struct Left : virtual Base {{ using Item = ::{namespace}::Item; }};\n"
                "struct Right : virtual Base {};\n"
                "struct Selected : Left, Right {};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.INDIRECT_VIRTUAL_BASE_DOMINANCE:
            return (
                "struct Base { using Item = ::first::Item; };\n"
                "struct Relay : virtual Base {};\n"
                f"struct Left : Relay {{ using Item = ::{namespace}::Item; }};\n"
                "struct Right : virtual Base {};\n"
                "struct Selected : Right, Left {};\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.CONTAINED_VIRTUAL_BASE_DOMINANCE:
            return (
                "struct Base { using Item = ::first::Item; };\n"
                "struct Shared : Base {};\n"
                f"struct Left : virtual Shared {{ using Item = ::{namespace}::Item; }};\n"
                "struct Right : virtual Shared {};\n"
                "struct Selected : Left, Right {};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.ALIASED_CLASS_BASE:
            base = "OldBase" if namespace == "first" else "NewBase"
            return (
                "struct OldBase { using Item = ::first::Item; };\n"
                "struct NewBase { using Item = ::published::first::Item; };\n"
                f"using SelectedBase = {base};\n"
                "struct Selected : SelectedBase {};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.CHAINED_CLASS_BASE_ALIAS:
            return (
                "namespace route {\n"
                "struct Base;\n"
                "typedef Base Initial;\n"
                f"struct Base {{ using Item = ::{namespace}::Item; }};\n"
                "using Chain = Initial;\n"
                "}\n"
                "struct Base { using Item = int; };\n"
                "typedef const route::Chain SelectedBase;\n"
                "struct Selected : SelectedBase {};\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.ALIASED_VIRTUAL_DOMINANCE:
            base = "OldBase" if namespace == "first" else "NewBase"
            return (
                "struct Root { using Item = ::first::Item; };\n"
                "using RootAlias = Root;\n"
                "struct OldBase : virtual RootAlias { using Item = ::first::Item; };\n"
                "struct NewBase : virtual RootAlias { using Item = ::published::first::Item; };\n"
                f"using SelectedBase = {base};\n"
                "struct Peer : virtual Root {};\n"
                "struct Selected : Peer, SelectedBase {};\n",
                "Selected::Item",
            )
        return "", None


RANKED_CALLBACK_LOOKUPS = {
    CallbackLookup.RANKED_DIRECTIVES,
    CallbackLookup.RANKED_LEXICAL,
    CallbackLookup.RANKED_TRANSITIVE,
}
CLASS_CALLBACK_LOOKUPS = {
    CallbackLookup.CLASS_USING_ALIAS,
    CallbackLookup.CLASS_TYPEDEF,
    CallbackLookup.NESTED_CLASS_ALIAS,
    CallbackLookup.INHERITED_CLASS_ALIAS,
    CallbackLookup.TRANSITIVE_CLASS_ALIAS,
    CallbackLookup.BASE_USING_ALIAS,
    CallbackLookup.MULTIPLE_CLASS_BASES,
    CallbackLookup.NONVIRTUAL_CLASS_DIAMOND,
    CallbackLookup.VIRTUAL_CLASS_DIAMOND,
    CallbackLookup.VIRTUAL_BASE_DOMINANCE,
    CallbackLookup.INDIRECT_VIRTUAL_BASE_DOMINANCE,
    CallbackLookup.CONTAINED_VIRTUAL_BASE_DOMINANCE,
    CallbackLookup.ALIASED_CLASS_BASE,
    CallbackLookup.CHAINED_CLASS_BASE_ALIAS,
    CallbackLookup.ALIASED_VIRTUAL_DOMINANCE,
}
TRANSPORTS = {"value": "", "lvalue": "&", "const-lvalue": "const &"}
CALLBACK_VARIATIONS = {Variation.CALLBACK, Variation.NAMESPACED_CALLBACK}


class Release(NamedTuple):
    alternate: bool
    second: bool
    spelling: Spelling = Spelling.PARAMETER_ALIAS

    @property
    def suffix(self) -> str:
        return f"{int(self.alternate)}{int(self.second)}"


class Field(NamedTuple):
    owner: str
    pointee: str
    name: str
    depth: int
    const_pointer: bool = False


def _field(release: Release, variation: Variation) -> Field:
    if variation is Variation.QUALIFICATION:
        pointee = "const element::Item" if release.second else "element::Item"
        return Field("api::D", pointee, f"qual{release.suffix}", 1, release.alternate)
    other = (
        "published::first::Item"
        if variation is Variation.NAMESPACED_CALLBACK
        else "second::Item"
    )
    pointee = other if release.second else "first::Item"
    if variation in CALLBACK_VARIATIONS:
        return Field("api::D", pointee, f"callback{release.suffix}", 1)
    deep = variation is Variation.DEPTH and release.alternate
    return Field(
        "peer::D" if variation is Variation.OWNER and release.alternate else "api::D",
        pointee,
        ("deep_" if deep else "") + ("right" if release.second else "left"),
        2 if deep else 1,
    )


def parameter_type(
    release: Release,
    indirection: str,
    *,
    variation: Variation = Variation.OWNER,
    name: str = "",
    top_const: bool = False,
    written: bool = False,
    imported_argument: str | None = None,
) -> str:
    field = _field(release, variation)
    declarator = f"{field.owner}::*{indirection}"
    if top_const:
        declarator += " const"
    if name:
        declarator += f" {name}"
    if variation in CALLBACK_VARIATIONS:
        argument = field.pointee
        if written and variation is Variation.NAMESPACED_CALLBACK:
            declarator = f"::{declarator}"
            argument = imported_argument or (
                "first::Item" if release.second else "::first::Item"
            )
        exception_spec = " noexcept" if release.alternate else ""
        return f"int (*{declarator})({argument}){exception_spec}"
    pointers = "*" * field.depth + ("const " if field.const_pointer else "")
    return f"{field.pointee} {pointers}{declarator}"


def build(
    root: Path,
    cc: str,
    standard: str,
    backend: str,
    release: Release,
    indirection: str,
    *,
    variation: Variation = Variation.OWNER,
    lookup: CallbackLookup = CallbackLookup.QUALIFIED,
) -> AbiSnapshot:
    root.mkdir()
    cxx = [cc, f"-std={standard}", "-pedantic-errors", "-x", "c++", "-"]
    header = root / "api.hpp"
    namespace = "published::first" if release.second else "first"
    import_declarations, argument = (
        lookup.declarations(namespace)
        if release.spelling is Spelling.DIRECT or not lookup.uses_directives
        else ("", None)
    )
    aliases = []
    for state in (Release(*bits) for bits in product((False, True), repeat=2)):
        alias = f"Field{state.suffix}"
        member = parameter_type(
            state,
            "",
            variation=variation,
            written=True,
        )
        aliases.append(f"using {alias} = {member};\n")
        slot = f"{alias} {indirection}".rstrip()
        aliases.append(f"using Slot{state.suffix} = {slot};\n")
    suffix = release.suffix
    canonical = parameter_type(release, indirection, variation=variation)
    aliased_member = (
        f"Field{suffix} {indirection}" if indirection else f"Field{suffix} const"
    )
    direct = parameter_type(
        release,
        indirection,
        variation=variation,
        top_const=not indirection,
        written=True,
        imported_argument=argument,
    )
    if variation in CALLBACK_VARIATIONS:
        literal = "true" if release.alternate else "false"
        direct = f"{direct.removesuffix(' noexcept')} noexcept({literal})"
    spelling = {
        Spelling.PARAMETER_ALIAS: f"Slot{suffix}",
        Spelling.MEMBER_POINTER_ALIAS: aliased_member,
        Spelling.DIRECT: direct,
    }[release.spelling]
    namespaced = variation is Variation.NAMESPACED_CALLBACK
    scope_start = "namespace published {\n" if namespaced else ""
    scope_end = "}\n" if namespaced else ""
    fallback = (
        "namespace farther { namespace selected = ::first; }\n"
        if lookup in RANKED_CALLBACK_LOOKUPS
        else ""
    )
    header.write_text(
        variation.value
        + fallback
        + scope_start
        + import_declarations
        + "".join(aliases)
        + f'extern "C" int {EXPORT}({spelling});\n'
        + scope_end,
        encoding="utf-8",
    )
    field = _field(release, variation)
    selected_pointer = "*(object.*field)" if field.depth == 2 else "object.*field"
    if variation in CALLBACK_VARIATIONS:
        setup = CALLBACK_INITIALIZERS.format(
            other="::published::first::Item" if namespaced else "::second::Item"
        )
        result_expression = f"(object.*field)(::{field.pointee}{{23}})"
    elif variation is Variation.QUALIFICATION:
        setup = (
            "  element::Item item{23};\n  api::D object{&item, &item, &item, &item};\n"
        )
        result_expression = "(object.*field)->marker"
    else:
        setup = f"  {field.owner} object{{}};\n  {field.pointee} item{{23}};\n"
        if field.depth == 2:
            setup += "  auto link = &item;\n  object.*field = &link;\n"
        else:
            setup += "  object.*field = &item;\n"
        result_expression = f"({selected_pointer})->marker"
    library = root / "libprobe.so"
    run(
        [*cxx, "-shared", "-fPIC", "-s", "-o", library],
        root,
        '#include "api.hpp"\n'
        + scope_start
        + f'extern "C" int {EXPORT}(Slot{suffix} field) {{\n'
        + setup
        + f"  return {result_expression};\n}}\n"
        + scope_end,
    )
    export = f"published::{EXPORT}" if namespaced else EXPORT
    run(
        [*cxx, "-L.", "-lprobe", "-o", "client"],
        root,
        '#include "api.hpp"\n#include <cstdio>\n'
        + f"static_assert(__is_same(decltype(&{export}), int (*)({canonical})));\n"
        + f'int main() {{ auto field = &{field.owner}::{field.name}; std::printf("%d\\n", {export}(field)); }}',
    )
    if EXPORT not in {
        line.split()[-1]
        for line in run(["nm", "-u", "client"], root).stdout.splitlines()
    }:
        raise ValueError(f"{release}: the frozen client does not import {EXPORT}")
    snapshot = inspect(
        library,
        header,
        backend,
        [f"-std={standard}"],
        castxml_compiler=cc,
        clang_compiler=cc,
    )
    param = snapshot.function_map[EXPORT].params[0]
    exact = (
        param.resolved_member_pointer_reference or param.resolved_member_pointer_type
    )
    expected_kind = "reference" if indirection else "pointer"
    actual = (exact, param.member_pointer_owner, param.kind.value, param.pointer_depth)
    expected = (canonical, field.owner, expected_kind, 0)
    if actual != expected:
        raise ValueError(f"{backend} {release}: expected {expected}, captured {actual}")
    return snapshot


def _source_accepts(
    root: Path,
    cc: str,
    standard: str,
    old: Release,
    indirection: str,
    variation: Variation,
    *,
    typed: bool,
) -> bool:
    export = (
        f"published::{EXPORT}" if variation is Variation.NAMESPACED_CALLBACK else EXPORT
    )
    if typed:
        param = parameter_type(old, indirection, variation=variation)
        client = f"int (*frozen)({param}) = &{export};"
    else:
        param = parameter_type(old, indirection, variation=variation, name="field")
        client = f"int call({param}) {{ return {export}(field); }}"
    result = run(
        [cc, f"-std={standard}", "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        '#include "api.hpp"\n' + client,
        check=False,
    )
    if result.returncode not in (0, 1):
        raise ValueError(result.stderr)
    return result.returncode == 0


def replay(
    root: Path,
    cc: str,
    standard: str,
    backend: str,
    indirection: str,
    *,
    reduced: bool = False,
    variation: Variation = Variation.OWNER,
    lookup: CallbackLookup = CallbackLookup.QUALIFIED,
) -> dict:
    if (
        lookup is not CallbackLookup.QUALIFIED
        and variation is not Variation.NAMESPACED_CALLBACK
    ):
        raise ValueError(
            "custom callback lookup requires the namespaced callback field"
        )
    cc = resolve_driver(cc)
    representative_spelling = (
        Spelling.PARAMETER_ALIAS
        if lookup is CallbackLookup.QUALIFIED
        else Spelling.DIRECT
    )
    canonical = tuple(
        Release(*bits, representative_spelling)
        for bits in product((False, True), repeat=2)
    )
    releases = (
        canonical
        if reduced
        else tuple(
            release._replace(spelling=spell)
            for release, spell in product(canonical, Spelling)
        )
    )
    paths = {release: root / f"release-{i}" for i, release in enumerate(releases)}
    types = {
        release: parameter_type(release, indirection, variation=variation)
        for release in releases
    }
    snapshots = {
        release: build(
            path,
            cc,
            standard,
            backend,
            release,
            indirection,
            variation=variation,
            lookup=lookup,
        )
        for release, path in paths.items()
    }
    source_clients = {
        (types[old], new, typed): _source_accepts(
            paths[new], cc, standard, old, indirection, variation, typed=typed
        )
        for old, new, typed in product(canonical, releases, (True, False))
    }
    rows = {}
    for old, new in product(releases, repeat=2):
        before, after = types[old], types[new]
        same = before == after
        result = CHECKER.judge(snapshots[old], snapshots[new])
        findings = sorted(
            (finding.kind, finding.symbol, finding.old_value, finding.new_value)
            for finding in result.findings
            # A public class alias can also have its own finding. The
            # class alias schedule certifies the exported function's findings.
            if lookup not in CLASS_CALLBACK_LOOKUPS or finding.symbol == EXPORT
        )
        typed = source_clients[before, new, True]
        direct = source_clients[before, new, False]
        frozen = observe_client(paths[old], paths[new]) if same else ()
        expected_direct = same
        if same:
            verdict, expected_findings = "NO_CHANGE", []
        else:
            if variation is Variation.QUALIFICATION:
                expected_direct = (
                    indirection != "&"
                    and (not old.alternate or new.alternate)
                    and (not old.second or new.second)
                    and (old.second == new.second or new.alternate)
                )
                verdict, kind = (
                    ("COMPATIBLE_WITH_RISK", "PARAM_POINTEE_QUALIFIER_ADDED")
                    if expected_direct
                    else ("API_BREAK", "PARAM_POINTEE_QUALIFIER_CHANGED")
                )
            else:
                verdict, kind = "BREAKING", "FUNC_PARAMS_CHANGED"
            expected_findings = [(kind, EXPORT, before, after)]
        if (result.verdict, findings, typed, direct, frozen) != (
            verdict,
            expected_findings,
            same,
            expected_direct,
            (23,) if same else (),
        ):
            raise ValueError(
                f"{backend} {old} -> {new}: {result.verdict}, {findings}, {typed=}, {direct=}, {frozen=}"
            )
        rows[old, new] = (
            before,
            after,
            result.verdict,
            findings,
            typed,
            direct,
            frozen,
        )
    for (old, new), observation in rows.items():
        representative = (
            old._replace(spelling=representative_spelling),
            new._replace(spelling=representative_spelling),
        )
        if observation != rows[representative]:
            raise ValueError(f"{old} -> {new}: spelling changed the observation")
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "standard": standard,
        "backend": backend,
        "indirection": indirection,
        "pointer_field": True,
        "varies_field_depth": variation is Variation.DEPTH,
        "field_qualification": variation is Variation.QUALIFICATION,
        "callback_field": variation in CALLBACK_VARIATIONS,
        "namespaced_callback_field": variation is Variation.NAMESPACED_CALLBACK,
        "callback_lookup": lookup.value,
        "compact_spelling": representative_spelling.value,
        "compiled_releases": len(releases),
        "executed_scenarios": len(rows),
        "compact_rows": [rows[pair] for pair in product(canonical, repeat=2)],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--std", choices=STANDARDS, default="c++20")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--transport", choices=TRANSPORTS, default="value")
    variations = parser.add_mutually_exclusive_group()
    variations.add_argument(
        "--vary-field-depth",
        dest="variation",
        action="store_const",
        const=Variation.DEPTH,
    )
    variations.add_argument(
        "--vary-field-qualification",
        dest="variation",
        action="store_const",
        const=Variation.QUALIFICATION,
    )
    variations.add_argument(
        "--vary-callback-field",
        dest="variation",
        action="store_const",
        const=Variation.CALLBACK,
    )
    variations.add_argument(
        "--vary-namespaced-callback-field",
        dest="variation",
        action="store_const",
        const=Variation.NAMESPACED_CALLBACK,
    )
    parser.set_defaults(variation=Variation.OWNER)
    parser.add_argument(
        "--callback-lookup",
        type=CallbackLookup,
        choices=list(CallbackLookup),
        default=CallbackLookup.QUALIFIED,
        metavar="{" + ",".join(lookup.value for lookup in CallbackLookup) + "}",
    )
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    if (
        args.transport == "const-lvalue"
        and args.variation is not Variation.QUALIFICATION
    ):
        parser.error("const-lvalue transport requires --vary-field-qualification")
    if (
        args.callback_lookup is not CallbackLookup.QUALIFIED
        and args.variation is not Variation.NAMESPACED_CALLBACK
    ):
        parser.error("--callback-lookup requires --vary-namespaced-callback-field")
    with tempfile.TemporaryDirectory(prefix="pointer-valued-member-fields-") as temp:
        report = replay(
            Path(temp),
            args.cc,
            args.std,
            args.backend,
            TRANSPORTS[args.transport],
            reduced=args.reduced,
            variation=args.variation,
            lookup=args.callback_lookup,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
