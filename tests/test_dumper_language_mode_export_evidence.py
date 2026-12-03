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

"""Unit-level (no real compiler) property coverage for
``dumper_toolchain._resolve_force_cpp``'s export-symbol-evidence fallback.

Split out of ``tests/test_dumper_coverage.py`` (that file is already over
its recorded ``architecture/debt.yaml`` no-growth baseline) rather than
growing it further -- see this repo's root ``AGENTS.md`` "Files that are
large — edit carefully": move responsibility to a properly-owned module
instead of trimming to fit.

Bug class ``extraction.language_mode_export_evidence`` (see
``tests/regressions/manifest.py``): a header with no structural C++ syntax
at all (a plain top-level function declaration -- no ``class``/
``namespace``/``template``/``extern "C"``) gives ``_detect_cpp_headers``
nothing to key on, so an unspecified ``lang`` auto-detected C even for a
header that is unambiguously part of a C++ library. Root-caused and fixed
for PR #1138 (the ``exported_not_public``/``public_not_exported``
contradictory-pair regression a real compiled C++ binary triggered end to
end -- see ``tests/test_crosscheck_language_mode_export_evidence.py`` for
the full compiled-binary reproduction). The binary's own already-computed
export table is checked last, only when every header-content heuristic
already in ``_resolve_force_cpp`` found nothing.
"""

from __future__ import annotations

import pytest

from abicheck.dumper import _resolve_force_cpp
from abicheck.extract.headers.ast_config import _header_declared_identifiers


@pytest.mark.parametrize(
    ("qualifiers", "return_type", "specifier"),
    (
        ("", "", "override"),
        (" const &", "", "final"),
        (" volatile &&", "", "override final"),
        (" const volatile &&", " -> int", "final override"),
        ("&&", "->int", "override"),
    ),
)
def test_member_virtual_specifiers_indicate_cpp(
    tmp_path, qualifiers: str, return_type: str, specifier: str
) -> None:
    header = tmp_path / "api.h"
    result = "auto" if return_type else "int"
    header.write_text(
        f"struct Derived : Base {{ {result} f(){qualifiers}{return_type} {specifier}; }};\n",
        encoding="utf-8",
    )
    assert _resolve_force_cpp(None, [header], None, ())


class TestResolveForceCppExportedSymbolEvidence:
    @pytest.mark.parametrize(
        ("identifier", "unrelated", "matching"),
        (
            ("final", "_Z15finalize_widgetv", "_Z5finalv"),
            ("override", "_Z18override_singletonv", "_Z8overridev"),
        ),
    )
    def test_contextual_identifier_requires_complete_length_prefix(
        self, tmp_path, identifier, unrelated, matching
    ):
        h = tmp_path / "h.h"
        h.write_text(f"struct options {{ int {identifier}; int new; }};\n")
        assert not _resolve_force_cpp(None, [h], None, (), frozenset({unrelated}))
        assert _resolve_force_cpp(None, [h], None, (), frozenset({matching}))

    def test_plain_header_stays_c_with_no_export_evidence(self, tmp_path):
        """No signal anywhere (no C++ syntax, no export evidence, e.g. a
        genuine header-only comparison with no binary at all) -- still C,
        unchanged from before this fix."""
        h = tmp_path / "h.h"
        h.write_text("int f(int x);\n", encoding="utf-8")
        assert _resolve_force_cpp(None, [h], None, ()) is False
        assert _resolve_force_cpp(None, [h], None, (), frozenset()) is False

    def test_itanium_mangled_export_forces_cpp(self, tmp_path):
        """The actual reported bug: a plain function declaration with a
        real Itanium-mangled export must force C++ mode."""
        h = tmp_path / "h.h"
        h.write_text("int main_op(int x);\n", encoding="utf-8")
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"_Z7main_opi"})) is True
        )

    def test_macho_itanium_mangled_export_forces_cpp(self, tmp_path):
        """Mach-O's own leading-underscore-decorated Itanium spelling is
        equally decisive evidence."""
        h = tmp_path / "h.h"
        h.write_text("int main_op(int x);\n", encoding="utf-8")
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"__Z7main_opi"})) is True
        )

    def test_msvc_mangled_export_forces_cpp(self, tmp_path):
        """MSVC's ``?``-prefixed decoration is equally decisive evidence."""
        h = tmp_path / "h.h"
        h.write_text("int main_op(int x);\n", encoding="utf-8")
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"?main_op@@YAHH@Z"}))
            is True
        )

    def test_bare_name_export_does_not_force_cpp(self, tmp_path):
        """A genuinely plain-C export (no mangling prefix at all) is not
        C++ evidence -- an ordinary C library must stay in C mode."""
        h = tmp_path / "h.h"
        h.write_text("int f(int x);\n", encoding="utf-8")
        assert _resolve_force_cpp(None, [h], None, (), frozenset({"f"})) is False

    def test_explicit_lang_c_wins_over_export_evidence(self, tmp_path):
        """An explicit ``--lang c`` always wins, even against a real
        Itanium-mangled export -- matching every other override in this
        function (structural C++ syntax, C++20 constructs, explicit std)."""
        h = tmp_path / "h.h"
        h.write_text("int main_op(int x);\n", encoding="utf-8")
        assert (
            _resolve_force_cpp("c", [h], None, (), frozenset({"_Z7main_opi"})) is False
        )

    def test_export_evidence_is_a_fallback_not_a_veto(self, tmp_path):
        """A header that already has real C++ syntax needs no export
        evidence at all -- an empty/irrelevant export set must not
        suppress the header-content signal."""
        h = tmp_path / "h.h"
        h.write_text("namespace ns { int f(); }\n", encoding="utf-8")
        assert _resolve_force_cpp(None, [h], None, (), frozenset({"f"})) is True

    def test_unrelated_cxx_export_elsewhere_in_binary_does_not_force_cpp(
        self, tmp_path
    ):
        """CodeRabbit review, fresh evidence: a genuinely plain-C header
        must not be forced into C++ mode merely because some *unrelated*
        header/TU in the same multi-header binary happens to export real
        C++ symbols. Concrete failure case: ``struct options { int new; };``
        is valid C -- ``new`` is a C++ reserved word, so forcing C++ mode
        on it breaks parsing outright. The export table here names a
        function (``other_cxx_func``) this header's own text never
        mentions at all -- correlation must reject it as evidence."""
        h = tmp_path / "options.h"
        h.write_text("struct options { int new; };\n", encoding="utf-8")
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"_Z14other_cxx_funcv"}))
            is False
        )

    def test_export_matching_this_headers_own_identifier_still_forces_cpp(
        self, tmp_path
    ):
        """Companion to the unrelated-export test above: when the export
        DOES correlate with a name this header's own text declares, C++
        mode is still (correctly) forced -- the fix narrows the evidence
        to per-header correlation, it does not disable the fallback."""
        h = tmp_path / "h.h"
        h.write_text("int compute(int x);\n", encoding="utf-8")
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"_Z7computei"})) is True
        )

    def test_contextual_override_needs_member_syntax_or_export_evidence(self, tmp_path):
        h = tmp_path / "h.h"
        h.write_text("int override(int);\n", encoding="utf-8")
        assert _resolve_force_cpp(None, [h], None, (), frozenset({"override"})) is False
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"_Z8overridei"})) is True
        )
        h.write_text(
            "struct Child : Parent { int f() const & override; };\n", encoding="utf-8"
        )
        assert _resolve_force_cpp(None, [h], None, ()) is True
        h.write_text("struct Child final : Parent {};\n", encoding="utf-8")
        assert _resolve_force_cpp(None, [h], None, ()) is True

    def test_coincidental_substring_without_length_prefix_does_not_correlate(
        self, tmp_path
    ):
        """A bare textual substring match is not enough -- the correlation
        requires the real Itanium length-prefix encoding of the declared
        identifier, not just the name appearing anywhere in the mangled
        string. ``compute`` appears inside ``_Z14recomputeStuff`` as a
        plain substring but not as the length-prefixed token ``"7compute"``
        (the export is a 14-character *different* identifier,
        ``recomputeStuff``, that merely happens to contain ``compute``), so
        this header's own ``compute`` declaration must not be matched to
        that unrelated export."""
        h = tmp_path / "h.h"
        h.write_text("int compute(int x);\n", encoding="utf-8")
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"_Z14recomputeStuffi"}))
            is False
        )


class TestHeaderDeclaredIdentifiersExcludesInactiveText:
    """CodeRabbit review, fresh evidence (second round, on the correlation
    fix itself): ``_header_declared_identifiers`` must only collect
    identifiers from ACTIVE, non-comment, non-literal declaration text --
    otherwise a name that merely appears in a comment or string literal
    would wrongly correlate against a real, unrelated export elsewhere in
    the binary, defeating the very per-header correlation the sibling
    class above tests -- one level less obviously than the original
    whole-binary-union bug it replaced."""

    def test_line_comment_does_not_contribute_an_identifier(self, tmp_path):
        h = tmp_path / "h.h"
        h.write_text("// TODO: compute this differently\nint real_decl(int x);\n")
        ids = _header_declared_identifiers([h])
        assert "compute" not in ids
        assert "real_decl" in ids

    def test_block_comment_does_not_contribute_an_identifier(self, tmp_path):
        h = tmp_path / "h.h"
        h.write_text("/* also compute here */\nint real_decl(int x);\n")
        ids = _header_declared_identifiers([h])
        assert "compute" not in ids
        assert "real_decl" in ids

    def test_string_literal_does_not_contribute_an_identifier(self, tmp_path):
        h = tmp_path / "h.h"
        h.write_text('const char *s = "compute";\nint real_decl(int x);\n')
        ids = _header_declared_identifiers([h])
        assert "compute" not in ids
        assert "real_decl" in ids

    def test_inactive_if_zero_block_does_not_contribute_an_identifier(self, tmp_path):
        h = tmp_path / "h.h"
        h.write_text("#if 0\nint compute(int x);\n#endif\nint real_decl(int x);\n")
        ids = _header_declared_identifiers([h])
        assert "compute" not in ids
        assert "real_decl" in ids

    def test_macro_definition_and_use_still_contribute_identifiers(self, tmp_path):
        """Control: active code -- including a macro's own name, its
        parameter names, and its body -- is real source text, not a
        comment/string/inactive-branch exclusion, so it must still
        correlate. (Known residual limitation, matching this repo's own
        documented-gap convention: a macro parameter name is real active
        text this heuristic cannot distinguish from a genuine declared
        name without a full preprocessor/macro-expansion evaluator, which
        is out of scope here -- the conservative direction, since it can
        only widen what correlation might confirm, never fabricate it.)"""
        h = tmp_path / "h.h"
        h.write_text("#define MY_MACRO(compute) foo(compute)\n")
        ids = _header_declared_identifiers([h])
        assert {"MY_MACRO", "compute", "foo"} <= ids

    def test_directive_name_is_excluded_only_at_the_directive_site(self, tmp_path):
        h = tmp_path / "h.h"
        h.write_text("#include <stddef.h>\n%:define LIMIT 8\nint final(int);\n")
        assert {"final", "LIMIT"} <= _header_declared_identifiers([h])
        assert {"include", "define"}.isdisjoint(_header_declared_identifiers([h]))
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"_Z7includei"})) is False
        )
        h.write_text("int include(int);\nint define(int);\n")
        assert {"include", "define"} <= _header_declared_identifiers([h])
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"_Z7includei"})) is True
        )

    def test_unicode_tokens_keep_the_whole_name_and_match_utf8_lengths(self, tmp_path):
        h = tmp_path / "h.h"
        h.write_text("int élan(int);\nint r·n(int);\n", encoding="utf-8")
        assert _header_declared_identifiers([h]) == {"élan", "r·n"}
        assert _resolve_force_cpp(None, [h], None, (), frozenset({"_Z5élani"})) is True
        assert _resolve_force_cpp(None, [h], None, (), frozenset({"_Z4r·ni"})) is True
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"_Z4élani", "_Z1ni"}))
            is False
        )

    def test_unicode_ucns_and_inactive_regions_are_handled_before_correlation(
        self, tmp_path
    ):
        h = tmp_path / "h.h"
        h.write_text(
            r"int \u{E9}lan(int); int r\N{MIDDLE DOT}n(int);"
            "\n"
            r"int \u00E9lan(int); int r\U000000B7n(int);"
            "\n"
            "#if 0\nint скрытый(int);\n#endif\n"
            "/* 漏 */ int visible(int);\n"
            'const char *s = "élan·literal";\n',
            encoding="utf-8",
        )
        assert _header_declared_identifiers([h]) == {"élan", "r·n", "visible", "s"}

    def test_end_to_end_comment_only_match_does_not_force_cpp(self, tmp_path):
        """Full-stack regression through ``_resolve_force_cpp``: a comment
        mentioning a name that happens to be a real C++ export elsewhere
        must not force this genuinely plain-C header into C++ mode."""
        h = tmp_path / "h.h"
        h.write_text("// TODO: compute this differently\nint f(int x);\n")
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"_Z7computei"})) is False
        )

    def test_end_to_end_string_literal_only_match_does_not_force_cpp(self, tmp_path):
        h = tmp_path / "h.h"
        h.write_text('const char *s = "compute";\nint f(int x);\n')
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"_Z7computei"})) is False
        )

    def test_end_to_end_inactive_if_zero_only_match_does_not_force_cpp(self, tmp_path):
        h = tmp_path / "h.h"
        h.write_text("#if 0\nint compute(int x);\n#endif\nint f(int x);\n")
        assert (
            _resolve_force_cpp(None, [h], None, (), frozenset({"_Z7computei"})) is False
        )
