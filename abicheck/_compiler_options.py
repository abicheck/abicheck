# SPDX-License-Identifier: Apache-2.0
"""Small predicates for forwarded compiler dialect options."""

from __future__ import annotations

import os
import shlex

from .model.gcc_switches import (
    GCC_CODEGEN_SWITCHES,
    GCC_SHARED_SWITCHES,
    machine_switch,
)
from .model.language_standard import (
    language_standard_is_cxx,
    language_standard_year,
    last_language_standard,
)

#: Matches ``shlex.shlex``'s own POSIX-mode default (space/tab/CR/LF) --
#: kept as an explicit constant so :func:`_split_gcc_options_windows`'s
#: hand-rolled tokenizer stays byte-for-byte compatible with plain
#: ``shlex.split`` wherever the two aren't deliberately diverging (see
#: that function's docstring for what does diverge and why).
_WHITESPACE = " \t\r\n"

#: Defines every clang AST pass adds so it can parse GCC's own headers.
#:
#: GCC >= 11 headers use the deallocator form of the malloc attribute,
#: ``__attribute__((__malloc__ (dealloc)))`` -- unconditionally in GCC's
#: ``omp.h``, which clang reaches whenever a GCC resource directory
#: (``/usr/lib/gcc/<triple>/<ver>/include``) is on the include path, as it is
#: for any run that also feeds castxml. clang rejects the argument form as a
#: hard error ("'__malloc__' attribute takes no arguments"), which failed the
#: whole AST pass. A function-like macro only expands when followed by
#: ``(``, so the plain ``__malloc__`` spelling (glibc's ``__attribute_malloc__``)
#: is untouched and only the argument form collapses to it; the dropped
#: deallocator carries no ABI fact any pass reads.
CLANG_GCC_HEADER_COMPAT_DEFINES: tuple[str, ...] = ("-D__malloc__(...)=__malloc__",)


#: GCC flags that select only the code the compiler emits and that clang (and
#: so castxml) rejects as an unknown argument. ``-mveclibabi=`` picks the vector
#: math library a vectorized loop calls: it defines no macro and changes no
#: declaration a parse sees, yet replaying it failed the whole header (L2/L3)
#: or source (L4) parse of a GCC build. The flag stays recorded as build
#: evidence (``compare/toolchain_flags`` compares it); only its replay into a
#: clang-based parse is skipped.
#: ``-fabi-version=``/``-fabi-compat-version=`` pick GCC's mangling and layout
#: revision, which clang spells ``-fclang-abi-compat=`` and numbers differently.
#: The register switches name registers clang may not let go of, and no
#: declaration shows them.
GCC_CODEGEN_ONLY_FLAG_PREFIXES: tuple[str, ...] = (
    "-mveclibabi=",
    "-fabi-version",
    "-fabi-compat-version",
    "-ffixed-",
    "-fcall-used-",
    "-fcall-saved-",
)


def replays_into_parse(flag: str) -> bool:
    """False for a captured compile flag that must not reach a clang-based parse."""
    if flag.startswith(GCC_CODEGEN_ONLY_FLAG_PREFIXES):
        return False
    return machine_switch(flag) not in GCC_CODEGEN_SWITCHES | GCC_SHARED_SWITCHES


#: Flags only the source-replay AST pass (L4/L5) adds. On an MSVC target clang
#: parses a template's body only once something instantiates it, so the same
#: template read with no body in one version and with its body in the next,
#: and adding an instantiation changed its body fingerprint (2026-12-05). Both
#: driver modes accept the flag and it is inert for C. The header pass (L2)
#: hashes no bodies and keeps clang's MSVC default: eager parsing can reject a
#: body calling a function declared later, which MSVC headers rely on, and a
#: header dump does not salvage a failed parse, while the source pass does.
SOURCE_AST_PARSE_FLAGS: tuple[str, ...] = ("-fno-delayed-template-parsing",)


def clang_ast_dump_tail(source: str) -> list[str]:
    """The fixed tail of a ``clang -ast-dump=json`` compile over *source*.

    Syntax-only, JSON AST to stdout; ``-ferror-limit=0`` keeps parsing past
    recoverable errors so one bad declaration does not blank the whole dump.
    Carries :data:`CLANG_GCC_HEADER_COMPAT_DEFINES`, which belongs on AST
    passes only -- never on a ``-E -dM`` macro pass, where it would be
    recorded as one of the translation unit's own macros.
    """
    return [
        *CLANG_GCC_HEADER_COMPAT_DEFINES,
        "-fsyntax-only",
        "-ferror-limit=0",
        "-Xclang",
        "-ast-dump=json",
        source,
    ]


def split_gcc_options(text: str) -> list[str]:
    """Quote-aware split of a ``--gcc-options``-style compiler-flags string
    (e.g. ``-DMSG="hello world" -DOK=1``).

    Five earlier revisions of this helper each traded away a real,
    independently-confirmed case (Codex review, every example below
    verified against real Python ``shlex`` output or this function
    directly):

    1. ``shlex.split(text, posix=os.name != "nt")`` -- the original,
       pre-existing pattern this helper replaced everywhere -- picked
       quote-collapsing behavior on POSIX and backslash-preserving
       behavior on Windows, but never both on the same platform: a quoted
       value with an embedded space (``-DMSG="hello world"``) silently
       split into malformed tokens on Windows specifically (the original
       regression this whole helper exists to fix; see
       ``tests/test_action_compile_context_parity.py::
       TestCompileContextForwardingParity::test_gcc_options_quoted_value_stays_one_token``).
    2. A hand-rolled ``shlex.shlex(text, posix=True)`` with ``escape=""``
       disabled everywhere, to *also* preserve a literal Windows path's
       backslashes (``-IC:\\mypath\\include``) unconditionally -- broke a
       real ``\\``-escaped character inside a quoted value
       (``-DVERSION=\\"1.2\\"``) and left ``shlex``'s default
       ``#``-starts-a-comment behavior active, silently truncating any
       token containing ``#`` (``-I/build/#generated``) and dropping every
       flag after it.
    3. Plain ``shlex.split(text, posix=True)`` everywhere -- fixed both of
       #2's regressions, but real POSIX escaping treats *any* unquoted
       backslash as an escape character, so an ordinary unquoted Windows
       path (``-IC:\\mypath\\include``, no quotes at all -- the single most
       common real shape this flag carries on Windows) got its backslashes
       silently eaten (``-IC:mypathinclude``), corrupting the include path
       for every migrated compiler command.
    4. A hand-rolled tokenizer (see :func:`_split_gcc_options_windows`
       below) applied unconditionally on *every* platform, escaping a
       backslash only before a quote character or whitespace -- fixed #3's
       Windows-path corruption, but item #1's original, always-correct
       POSIX behavior (real ``shlex``, honoring *every* backslash escape,
       e.g. ``-DVAR=\\$HOME`` -> ``-DVAR=$HOME``, ``-DREGEX=a\\*b`` ->
       ``-DREGEX=a*b``) never needed fixing in the first place -- #1's bug
       was Windows-only (``posix=False`` there, not POSIX's own
       ``posix=True``), so applying a Windows-shaped compromise to POSIX
       too was an unforced, unnecessary change of real, working behavior.
    5. The same tokenizer, now correctly platform-gated to Windows only,
       but still escaping a backslash before whitespace (kept from #4, to
       *also* satisfy real POSIX's ``-DMSG=hello\\ world`` -> ``-DMSG=hello
       world`` idiom even though the POSIX branch already handles real
       POSIX input on its own) -- created a genuine Windows-specific
       ambiguity with the *far* more common shape of a path ending in a
       trailing directory separator right before the next flag
       (``-IC:\\sdk\\ -DOK=1``): the separator and the following space were
       swallowed into one corrupted token instead of staying two separate
       ones. Since nothing on the Windows branch depends on replicating a
       POSIX-only escaping idiom real Windows shells don't even use,
       :func:`_split_gcc_options_windows` no longer treats whitespace as
       escapable at all -- only a quote character, which cannot be
       confused with a real, unescaped path component the way whitespace
       can.
    6. The same tokenizer, still treating a bare ``'`` outside quotes as a
       real POSIX single-quote grouping delimiter (matching item #3's
       POSIX branch) -- but a Windows path or filename can legally contain
       a literal apostrophe (e.g. ``O'Brien``), which POSIX single-quote
       parsing is not: an unquoted ``-IC:\\Users\\O'Brien\\include`` opened
       a quoted region at the apostrophe and then found no closing ``'``,
       raising ``ValueError`` and aborting header extraction outright, and
       a value like ``-DCHAR='x'`` (a real, if unusual, C character-
       constant macro value) silently lost its quote characters, changing
       the macro's meaning. Unlike ``"`` (illegal in every Windows
       filename, so treating it as a real delimiter never conflicts with
       genuine unescaped path content), ``'`` is an ordinary, legal
       Windows path/filename character with no POSIX-shell-adjacent
       meaning on Windows at all (``cmd.exe``/PowerShell don't treat it
       specially either) -- so :func:`_split_gcc_options_windows` no
       longer treats ``'`` as special in any way, outside or inside
       double quotes: it is always literal, never a grouping delimiter
       and never escapable (escaping it would be meaningless once it
       carries no special meaning to escape).
    7. The double-quote branch still followed real POSIX double-quote
       escaping unconditionally, which collapses ``\\\\`` to a single
       ``\\`` -- but a quoted Windows UNC path (``-I"\\\\server\\share
       path\\include"``) legitimately starts with a literal two-backslash
       prefix, and that collapse silently turned it into a single-slash,
       non-UNC path the compiler can't resolve. Since real POSIX escaping
       inside quotes is not something anything on this Windows-only branch
       needs to replicate for its own sake (the same reasoning item #5
       already applied to backslash-before-whitespace), only a backslash
       immediately escaping the closing quote character itself is treated
       as an escape now; any other backslash inside quotes -- including a
       doubled one -- is left completely literal, so ``\\\\server\\share``
       survives intact.

    The fix is not a cleverer single grammar (#2-#4 each tried and
    regressed something with one) -- it's recognizing that #1's underlying
    ``posix=os.name != "nt"`` branch was never wrong for choosing to
    special-case Windows; it only implemented the Windows branch *badly*
    (``posix=False`` skips quote-parsing and escaping almost entirely,
    which is what made the original CI-failing quoted-value test fail).
    So this keeps the platform branch, but fixes what's actually inside
    it: POSIX still gets plain, unmodified ``shlex.split(text,
    posix=True)`` (identical to every ``gcc_options``-consuming call site's
    historical behavior on Linux/macOS -- zero behavior change, so nothing
    that already worked there can regress), and only Windows gets the
    hand-rolled :func:`_split_gcc_options_windows`, which fixes the
    original quoted-value bug *and* preserves an unquoted Windows path's
    backslashes -- both real improvements over Windows's own historical
    ``posix=False`` behavior, which supported neither.

    Raises ``ValueError`` on malformed input (e.g. an unbalanced quote),
    the same way ``shlex.split`` does -- callers that need to tolerate
    that already catch it.
    """
    return split_command_line(text)


def split_command_line(
    text: str, *, cl_style: bool | None = None, strict: bool = True
) -> list[str]:
    """Tokenize a compiler command line or one ``@response-file`` body.

    The single owner of compiler-command tokenization: every site that splits
    a compile-database ``command``, a make/ninja recipe, a compiler-recorded
    command line, or a ``-###`` job line routes here, so the same text cannot
    parse differently between two call sites on one host. The old
    ``shlex.split(text, posix=os.name != "nt")`` pattern is retired in favour
    of this function; ``build_context`` no longer keeps its own MSVC tokenizer.

    *cl_style* picks the quoting convention: ``True`` for MSVC/``cl.exe``
    argv rules (:func:`_split_gcc_options_windows`), ``False`` for POSIX
    shell quoting (``shlex.split(text, posix=True)``). ``None`` (the default)
    picks by ``os.name`` -- the convention of the host whose build system
    wrote the text, which is what make/ninja transcripts and compile
    databases use. Choosing by the *invoked driver* (``clang-cl`` vs.
    ``clang++``) is the caller's job, not this function's.

    *strict* only affects the MSVC branch: ``False`` closes an unterminated
    quote instead of raising ``ValueError``. The POSIX branch always raises
    ``ValueError`` on malformed quoting, the way ``shlex`` does.
    """
    if cl_style is None:
        cl_style = os.name == "nt"
    if cl_style:
        return _split_gcc_options_windows(text, strict=strict)
    return shlex.split(text, posix=True)


def _split_gcc_options_windows(text: str, *, strict: bool = True) -> list[str]:
    """Tokenize *text* by :func:`_tokenize_windows`'s rule; an unterminated
    quote raises ``ValueError`` when *strict*, else closes at end of text."""
    tokens, unterminated = _tokenize_windows(text)
    if unterminated and strict:
        raise ValueError("No closing quotation")
    return tokens


def _tokenize_windows(text: str) -> tuple[list[str], bool]:
    """The Windows-only half of :func:`split_gcc_options` -- see that
    function's docstring (item #4) for why this exists as a separate,
    platform-gated branch rather than applying everywhere.

    Implements the standard Windows command-line backslash/quote parsing
    rule (the same one ``CommandLineToArgvW`` and real MSVC-family command
    lines use, not a bespoke grammar): backslashes are literal unless they
    immediately precede a double-quote character, in which case a *run* of
    ``k`` consecutive backslashes followed by ``"`` contributes ``k // 2``
    literal backslashes, and then:

    - if ``k`` is even, the ``"`` is a real delimiter (toggles whether the
      parser is currently "inside quotes");
    - if ``k`` is odd, the trailing backslash escapes the ``"``, which is
      appended as a literal character instead of toggling anything.

    A single, unified "in quotes" boolean governs the whole string (not a
    separate outside-quotes/inside-quotes code path, unlike this
    function's earlier item #4-#7 revisions) -- a bare ``"`` with no
    preceding backslash is just the ``k == 0`` case of the same rule, and
    always toggles. Whitespace is a token separator only while not inside
    quotes; a bare ``'`` is never special anywhere (see item #6 below) --
    it always falls through to the plain "ordinary character" case, so an
    apostrophe in a path or macro value survives unchanged either way.

    Six earlier revisions of this function (and, before it existed, of
    :func:`split_gcc_options` applying one grammar to every platform) each
    traded away a real, independently-confirmed case -- see that
    function's own docstring for the full history through item #7. This
    revision (item #8) is not one more hand-patch on top of that history;
    it replaces the whole hand-rolled "outside quotes: only a
    backslash-before-quote is special; inside quotes: only a
    backslash-before-quote is special, but as a *separate* code path with
    its own rules" design with the one real rule Windows command lines
    actually use, closing an entire remaining class of bug at once: item
    #7's separate inside-quotes handling could not correctly *close* a
    quoted region that ends in an even run of backslashes right before the
    closing quote (e.g. a quoted Windows path ending in a directory
    separator, ``-I"C:\\Program Files\\SDK\\\\"``) -- it treated the final
    backslash as escaping the quote regardless of parity, consuming what
    should have been the closing delimiter and raising ``ValueError`` on
    the resulting unterminated quote. Under the real parity rule, ``k=2``
    (even) contributes one literal backslash and closes the quote, exactly
    matching what a real Windows compiler driver would parse.

    Verified against every case the earlier revisions were built for,
    confirming none regressed under the unified rule: a quoted value with
    an embedded space (``-DMSG="hello world"``) stays one token; an
    unquoted backslash before whitespace or end of string is preserved
    literally, keeping a trailing directory separator right before the
    next flag as two tokens (``-IC:\\sdk\\ -DOK=1``); a single backslash
    before a quote character, quoted or not, escapes exactly that quote
    (``-DVERSION=\\"1.2\\"`` -> one token ``-DVERSION="1.2"``, matching
    plain POSIX ``shlex``); an ordinary unquoted Windows path's
    backslashes survive untouched (``-IC:\\mypath\\include``); a quoted
    value's *interior* single backslashes (not immediately before the
    closing quote) also survive untouched, matching item #7
    (``-DPATH="C:\\a\\b"`` -> ``-DPATH=C:\\a\\b``, and a quoted UNC path's
    leading ``\\\\server\\share`` prefix survives intact); an apostrophe
    never raises or opens grouping, quoted or not
    (``-DCHAR='x'``, ``-IC:\\Users\\O'Brien\\include``); and a genuinely
    unterminated quote (an odd, unresolved "still inside quotes" state at
    end of string) still raises ``ValueError``, the same way plain
    ``shlex.split`` does.
    """
    tokens: list[str] = []
    current: list[str] = []
    have_current = False
    in_quotes = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            # A run of consecutive backslashes is only special when
            # followed by a quote character -- otherwise every backslash
            # in the run is literal, regardless of quoting state (see the
            # docstring above).
            j = i
            while j < n and text[j] == "\\":
                j += 1
            run_length = j - i
            if j < n and text[j] == '"':
                have_current = True
                current.append("\\" * (run_length // 2))
                if run_length % 2 == 1:
                    # Odd run: the trailing backslash escapes the quote --
                    # a literal `"` character, quoting state unchanged.
                    current.append('"')
                else:
                    # Even run: the quote is a real delimiter.
                    in_quotes = not in_quotes
                i = j + 1
            else:
                current.append("\\" * run_length)
                have_current = True
                i = j
            continue
        if ch == '"':
            # k == 0 case of the same rule above: an unescaped quote is
            # always a real delimiter.
            in_quotes = not in_quotes
            have_current = True
            i += 1
            continue
        if ch in _WHITESPACE and not in_quotes:
            if have_current:
                tokens.append("".join(current))
                current = []
                have_current = False
            i += 1
            continue
        # Ordinary character (a bare `'` included -- see the docstring
        # above for why it's never special on this platform), literal
        # whether inside or outside quotes.
        current.append(ch)
        have_current = True
        i += 1
    if have_current:
        tokens.append("".join(current))
    return tokens, in_quotes


def has_explicit_std(
    gcc_options: str | None, gcc_option_tokens: tuple[str, ...] = ()
) -> bool:
    """Return whether forwarded options explicitly select any language standard.

    Known, narrower residual gap (Codex review, fresh evidence, not fixed
    here): recognizes only ``-std=``/``/std:``, not GCC's standard-selecting
    *alias* ``-ansi`` (``-std=c90``/``-std=c++98`` depending on language mode
    -- verified against a real compiler: ``g++ -ansi`` reports
    ``__cplusplus=199711L``, not the default ``201703L``). A forwarded
    ``-ansi`` therefore reads as "no explicit standard" everywhere this
    function gates on it -- both ``dumper_ast_config.py``'s command builders
    (which would then append their own ``-std=gnu11``/``-std=gnu++20``
    *after* a user's ``-ansi``, silently overriding it via last-flag-wins)
    and ``dumper_toolchain._resolve_standard_provenance`` (which would then
    probe or report a forced standard that never actually parsed the
    headers). A correct fix needs ``-ansi`` recognized here (its resolved
    value depends on the caller's language mode, which this function does
    not currently receive) *and* every one of this function's several
    call sites across ``dumper_ast_config.py``/``dumper_toolchain.py``/
    ``service_compare_evidence.py``/
    ``dry_run_estimate.py`` re-verified against the new signature -- a genuine,
    cross-cutting change, not a follow-up to one caller.

    A second, independent known gap (Codex review on PR #816, fresh
    evidence, not fixed here): a compiler response file (``gcc_option_tokens
    = ("@flags.rsp",)``) whose *own* contents select ``-std=...`` is
    entirely invisible here -- this function only ever looks at the literal
    ``@flags.rsp`` token, never the file it names. A caller forwarding an
    explicit standard exclusively through a response file therefore reads
    as "no explicit standard" here, the same false-negative shape as the
    ``-ansi`` gap above, and it feeds the same consumer:
    ``dumper_toolchain._stamp_ast_parser`` stamps
    ``ast_toolchain["language_standard_explicit"] = "0"`` from this
    function's answer, which ``comparability.
    _language_standard_content_divergence_corroborated`` then trusts as
    proof neither side pinned a standard explicitly -- so two sides whose
    response files select genuinely different standards could still be
    waived as a purely content-driven mode divergence. Expanding a response
    file safely needs the same trust-boundary care this codebase already
    applies to ``@file`` expansion elsewhere (see
    ``depfile_args_from_argv``'s ``trusted_root`` parameter and its own
    "Known gaps" entry in ``AGENTS.md``) -- resolving *this* file relative
    to *which* directory, and refusing to read outside it, is a real design
    question this function's two-argument, filesystem-free signature has no
    way to answer today. A correct fix needs that trust boundary threaded
    into this function's signature and re-verified at every call site named
    above, not a same-PR patch under continued review pressure.
    """
    if gcc_options and ("-std=" in gcc_options or "/std:" in gcc_options):
        return True
    return any(("-std=" in token or "/std:" in token) for token in gcc_option_tokens)


def has_explicit_cpp_std(
    gcc_options: str | None, gcc_option_tokens: tuple[str, ...] = ()
) -> bool:
    """Return whether forwarded options explicitly select a C++ dialect."""
    tokens = list(gcc_option_tokens)
    if gcc_options:
        try:
            tokens.extend(split_gcc_options(gcc_options))
        except ValueError:
            # Same rule as explicit_language_standard's identical guard just
            # below: malformed --gcc-options (e.g. an unbalanced quote) must
            # not abort the dump (Codex review, fresh evidence -- this
            # sibling helper previously disagreed with that one on the same
            # failure mode).
            pass
    for token in tokens:
        normalized = token.lower()
        if normalized.startswith("--"):
            # GCC/Clang accept the GNU long-option spelling (--std=c++17) as
            # an alias for -std=c++17; strip one dash so both are recognized.
            normalized = normalized[1:]
        if normalized.startswith("-std=") and "++" in normalized.partition("=")[2]:
            return True
        if normalized.startswith("/std:c++"):
            return True
    return False


def explicit_c_standard(
    gcc_options: str | None, gcc_option_tokens: tuple[str, ...] = ()
) -> bool:
    """Whether the last explicitly forwarded standard is a recognised C
    edition (``c11``, ``gnu17``, ``iso9899:1999``, ...), not a C++ one."""
    spelling = explicit_language_standard(gcc_options, gcc_option_tokens)
    return (
        spelling is not None
        and not language_standard_is_cxx(spelling)
        and language_standard_year(spelling) is not None
    )


def explicit_language_standard(
    gcc_options: str | None, gcc_option_tokens: tuple[str, ...] = ()
) -> str | None:
    """Return the last explicitly forwarded ``-std=``/``--std=``/``/std:``
    value, or ``None`` if forwarded options select none (ADR-050 D1's
    ``language_standard`` profile field).

    Last-wins, matching real compiler flag precedence — a later ``-std=``
    overrides an earlier one on the same command line. ``gcc_options`` is
    split and placed before ``gcc_option_tokens``, mirroring the actual
    frontend command lines built in ``dumper_ast_config.py`` (both castxml
    and clang append ``gcc_options`` first, then ``gcc_option_tokens``), so
    a later token in ``gcc_option_tokens`` correctly wins over an earlier
    one in ``gcc_options``. Deliberately does **not** reconstruct a
    frontend's own auto-injected default (e.g. castxml forcing
    ``-std=gnu11``/``-std=gnu++20`` when the caller supplied none — see
    ``dumper_ast_config.py``'s ``_build_castxml_cmd``); only what the
    caller actually asked for.
    """
    tokens: list[str] = []
    if gcc_options:
        try:
            tokens = split_gcc_options(gcc_options)
        except ValueError:
            # Malformed --gcc-options (e.g. an unbalanced quote) must not
            # abort the dump (Codex review, PR #624 follow-up, same rule
            # already applied to dumper_contract.py's own shlex.split call):
            # this is the ADR-050 profile-fingerprint path, invoked
            # unconditionally on every header-based dump, so a crash here
            # would be a new failure mode a pre-ADR-050 dump never had.
            pass
    tokens.extend(gcc_option_tokens)
    return last_language_standard(tokens)


def explicit_target_triple(
    gcc_options: str | None,
    gcc_option_tokens: tuple[str, ...] = (),
    *,
    cl_style: bool = False,
) -> str | None:
    """Return the last explicitly forwarded Clang ``-target``/``--target=``
    triple, or ``None`` if forwarded options request none.

    Exists so a caller can recover *what was actually asked for* when a
    live ``clang -print-target-triple`` probe of the configured compiler
    fails (a compiler resolution mismatch, a sandboxed/restricted CI
    runner, a compiler build that doesn't support the flag): a probe
    failure on its own carries no information about whether the caller
    requested a specific (possibly non-native) target at all, and
    ``model.name_decoration.macho_underscore.is_darwin_target``'s own
    ``sys.platform`` fallback for a probe failure is only safe when NO
    explicit ``--target=`` was requested — an explicit, non-Darwin
    cross-target (e.g. ``--target=x86_64-unknown-linux-gnu`` run on a
    macOS host) must never be silently reinterpreted as Darwin just
    because the probe that would have confirmed it happened to fail
    (Codex review, fresh evidence).

    Same last-wins/tokenizing convention as :func:`explicit_language_standard`
    (``gcc_options`` split and placed before ``gcc_option_tokens``, matching
    the real frontend command lines) — only the recognized flag spelling
    differs: a generic (GNU-driver) Clang accepts ``-target <value>`` (a
    following, separate argument) and ``--target=<value>``/``-target=<value>``
    (attached).

    ``cl_style=True`` narrows recognition to the two spellings a CL/MSVC-
    compatibility-mode driver (``clang-cl``/``dpcpp-cl``, or a generic
    ``clang`` given ``--driver-mode=cl``) actually honors: the attached,
    double-dash ``--target=<value>``, and the separate-argument,
    single-dash ``-target <value>``. Fresh Codex review evidence (three
    rounds, the third correcting the second): a real
    ``clang-cl -target <value> -print-target-triple`` exits successfully
    and prints back ``<value>``, so that separate short spelling IS
    honored despite looking like the attached-vs-separate distinction that
    matters for the other two spellings; only the attached, single-dash
    ``-target=<value>`` and the separate, double-dash ``--target <value>``
    complete with an "unknown argument ignored" warning and are *not*
    applied. Recovering only the two genuinely-honored spellings under CL
    mode still reflects what the driver actually did, where the
    unrestricted parse (correct for a GNU-style driver) would recover a
    value the driver silently dropped.

    Under ``cl_style=True``, a token is also recognized after stripping a
    leading ``/clang:`` forwarding prefix — ``clang-cl``'s documented
    mechanism for passing an argument straight through to the underlying
    Clang driver (``clang-cl /clang:--target=x86_64-apple-darwin`` is
    confirmed to select that target — Codex review, fresh evidence). This
    is a general normalization, not a one-off case: it reuses the exact
    same honored-spelling check above for whatever the stripped token
    turns out to be, attached or the first half of a separate pair alike.

    ANY ``@response-file``/``--config=<file>`` token forwarded, regardless
    of its position relative to a visible target, voids recovery back to
    ``None``: its own invisible contents could carry a further target
    that overrides an EARLIER visible one (a real compiler processes
    arguments left to right, later wins — Codex review, fresh evidence:
    ``clang --target=x86_64-unknown-linux-gnu @darwin.rsp
    -print-target-triple`` genuinely reports Darwin when the response
    file itself sets that; a real ``--config=<file>`` invocation confirms
    the identical shape), but one BEFORE the visible target is not safe
    either: real Clang determines its CL-vs-GNU driver mode from an early
    scan of the *entire* argument list, these included, so one preceding
    the target could just as easily flip the mode a caller's own
    ``cl_style`` was computed under, changing which spellings are even
    honored for the visible token that follows (CodeRabbit review, fresh
    evidence). With no way to see inside the file, the only safe answer
    once either is forwarded is "unknown" — not "trust whatever is
    visible". See :func:`_opaque_option_source_tokens`.
    """
    tokens: list[str] = []
    if gcc_options:
        try:
            tokens = split_gcc_options(gcc_options)
        except ValueError:
            # Same rule as explicit_language_standard's identical guard
            # above: malformed --gcc-options must not abort the dump.
            pass
    tokens.extend(gcc_option_tokens)
    if _opaque_option_source_tokens(tokens):
        return None
    if cl_style:
        tokens = [
            token[len("/clang:") :] if token.startswith("/clang:") else token
            for token in tokens
        ]
    value: str | None = None
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token.startswith("--target="):
            value = token[len("--target=") :]
        elif not cl_style and token.startswith("-target="):
            value = token.partition("=")[2]
        elif token == "-target" and i + 1 < len(tokens):
            value = tokens[i + 1]
            i += 1
        elif not cl_style and token == "--target" and i + 1 < len(tokens):
            value = tokens[i + 1]
            i += 1
        i += 1
    return value


def _forwarded_driver_mode_override(
    gcc_options: str | None, gcc_option_tokens: tuple[str, ...] = ()
) -> str | None:
    """The last explicitly-forwarded ``--driver-mode=<value>``, or ``None``
    if none was forwarded. Shared by :func:`effective_driver_mode_is_cl`
    and :func:`forwarded_driver_mode_token`.
    """
    tokens: list[str] = []
    if gcc_options:
        try:
            tokens = split_gcc_options(gcc_options)
        except ValueError:
            pass
    tokens.extend(gcc_option_tokens)
    override: str | None = None
    for token in tokens:
        if token.startswith("--driver-mode="):
            override = token[len("--driver-mode=") :]
    return override


def forwarded_driver_mode_token(
    gcc_options: str | None, gcc_option_tokens: tuple[str, ...] = ()
) -> tuple[str, ...]:
    """The last explicitly-forwarded ``--driver-mode=<value>`` token, as a
    single-element tuple ready to splice into a re-probe's own argument
    list, or ``()`` if none was forwarded.

    Exists so a caller re-probing ``clang_bin`` with a deliberately
    narrowed argument list (e.g. :func:`dumper._run_clang`'s bare,
    option-free re-probe of a probe-failure fallback) can still preserve
    the one option that changes Clang's own *interpretation* of that
    narrowed probe -- an explicit ``--driver-mode=`` override changes
    whether the SAME binary parses as a CL-style or GNU-style driver, so
    dropping it entirely would silently revert to the binary's own
    name-based default (Codex review, fresh evidence: a real
    ``clang-cl --driver-mode=g++ -print-target-triple`` reports the host
    GNU target, while a bare ``clang-cl -print-target-triple`` reports
    Windows -- two different answers for the identical binary, so a
    stripped-down re-probe that omits the override would silently record
    the wrong one for a probe that had it configured)."""
    override = _forwarded_driver_mode_override(gcc_options, gcc_option_tokens)
    return () if override is None else (f"--driver-mode={override}",)


def effective_driver_mode_is_cl(
    is_cl_style_name: bool,
    gcc_options: str | None,
    gcc_option_tokens: tuple[str, ...] = (),
) -> bool:
    """The actually-effective driver mode (CL/MSVC-compatibility vs.
    GNU-style), not just a name-only guess.

    A binary's own basename (``clang-cl``/``dpcpp-cl`` vs. a plain
    ``clang``/``clang++``) only picks the *default* mode; an explicit,
    forwarded ``--driver-mode=<value>`` OVERRIDES that default in either
    direction, and clang applies last-option-wins when more than one is
    given. Two real, evidenced invocation shapes this must resolve
    identically:

    - ``clang --driver-mode=cl ...`` (a replayed compile unit's own form --
      see ``buildsource.header_compile_context``'s "Preserve an explicit
      --driver-mode=cl" docstring): a GNU-named binary switched INTO CL
      mode.
    - ``clang-cl --driver-mode=g++ ...`` (a real ``clang-cl --driver-mode=
      g++ -print-target-triple`` reports a GNU-shaped target -- Codex
      review, fresh evidence): a CL-named binary switched OUT of CL mode.

    Earlier revisions of this check OR'd a name-only test with "was
    --driver-mode=cl forwarded", which answered the first shape but not
    the second (a name-only `True` was never revocable). Determining the
    single effective mode -- the last ``--driver-mode=`` override if any,
    else the name -- covers both by construction instead of accumulating
    a third one-off case alongside the first two.
    """
    override = _forwarded_driver_mode_override(gcc_options, gcc_option_tokens)
    if override is not None:
        return override == "cl"
    return is_cl_style_name


def _opaque_option_source_tokens(tokens: list[str]) -> bool:
    """Whether ``tokens`` forwards an external options source this module
    cannot see into: a Clang/GCC ``@response-file`` token, an explicit
    ``--config=<file>``/``--config <file>``, or a ``--config-user-dir=
    <dir>``/``--config-system-dir=<dir>`` (real Clang, confirmed by
    invocation: a directory pointing at an implicitly-loaded
    ``clang.cfg`` is honored by both AST generation and
    ``-print-target-triple`` with no explicit ``--config=`` at all,
    exactly like a response file -- Codex review, fresh evidence; only
    the attached ``=`` spelling is honored for either directory flag, a
    separate-argument form completes with "unknown argument"). Shared by
    :func:`explicit_target_triple` and :func:`forwards_response_file`.
    """
    for i, token in enumerate(tokens):
        if token.startswith("@") and len(token) > 1:
            return True
        if token.startswith(
            ("--config=", "--config-user-dir=", "--config-system-dir=")
        ):
            return True
        if token == "--config" and i + 1 < len(tokens):
            return True
    return False


def forwards_response_file(
    gcc_options: str | None, gcc_option_tokens: tuple[str, ...] = ()
) -> bool:
    """Whether forwarded options include an unexpanded ``@response-file``
    or an explicit ``--config=<file>``, whose contents this module cannot
    see without actually reading and re-tokenizing that file on disk (a
    real compile toolchain expands/applies it natively at invocation time;
    :func:`explicit_target_triple` and :func:`effective_driver_mode_is_cl`
    only ever see the literal ``@path``/``--config=<file>`` token).

    Exists so a caller with no other explicit-target evidence can tell
    "genuinely nothing else was requested" from "something may be hidden
    in an unexpanded response/config file" -- either can carry its own
    ``-target``/``--driver-mode=`` and is a real, working invocation shape
    (Codex review, fresh evidence: ``tests/test_dumper_clang.py``'s own
    ``test_configured_target_triple_honors_clang_response_file`` proves a
    real compiler process honors a response file; a real Clang invocation
    with ``--config=<file>`` confirms the same for a config file), so a
    probe failure there must not fall back to a `sys.platform` guess that
    could easily be wrong in either direction. Deliberately does not
    attempt to read/expand either file itself -- response-file quoting is
    platform-specific (POSIX shell-like vs. Windows) and duplicating a
    compiler's own expansion logic here would be speculative machinery
    this narrow uncertainty check doesn't need; conservatively assuming
    "unknown" is sufficient.
    """
    tokens: list[str] = []
    if gcc_options:
        try:
            tokens = split_gcc_options(gcc_options)
        except ValueError:
            pass
    tokens.extend(gcc_option_tokens)
    return _opaque_option_source_tokens(tokens)


def language_standard_field(
    lang: str | None,
    gcc_options: str | None,
    gcc_option_tokens: tuple[str, ...] = (),
    *,
    resolved_standard: str | None = None,
) -> str | None:
    """ADR-050 D1's ``language_standard`` profile field: combines the
    explicit ``--lang`` mode (if any) with the dump's actual C/C++ standard.

    A same-executable, no-``-std=`` dump differing only by ``lang="c"`` vs.
    ``lang="c++"`` must still fingerprint differently — the actual frontend
    command forces a different language mode (``-x c`` vs. C++ default)
    regardless of whether an explicit standard was also given (Codex
    review, PR #624 follow-up).

    *resolved_standard*, when given, is ``AbiSnapshot.ast_resolved_standard``
    (schema v15, P1 toolchain-provenance audit) — the frontend's own
    *resolved* standard, which is a strict superset of the explicit-``-std=``
    value this function used to fall back to alone: it already reproduces
    that value verbatim when one was given, but also captures the case this
    function's own docstring used to flag as a gap — pure content-based
    auto-detection (no explicit ``--lang``/``-std=``, header content alone
    triggering the C++20 requires/concept heuristic's forced ``gnu++20``).
    Without this, two dumps that differ only by one side's headers silently
    triggering that heuristic shared an identical ``profile_fingerprint``
    despite having been parsed under genuinely different dialects — the
    comparability gate (:func:`abicheck.comparability.check_contracts_comparable`)
    had nothing to catch that divergence on. Preferred over the raw
    explicit-``-std=`` parse whenever given; falls back to the old
    explicit-only behaviour when ``None`` (a non-header dump, or a caller
    that hasn't threaded the resolved value through).
    """
    lang_mode = (lang or "").strip().lower()
    standard = resolved_standard or explicit_language_standard(
        gcc_options, gcc_option_tokens
    )
    if lang_mode and standard:
        return f"{lang_mode}:{standard}"
    return standard or (lang_mode or None)
