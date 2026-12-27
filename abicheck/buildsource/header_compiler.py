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

"""Resolve compile database compiler tokens for public-header replay."""

from __future__ import annotations

import logging
import platform
import re
import shutil
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from ..extract.compiler_driver import is_adaptivecpp_driver
from .abi_flags import ADAPTIVECPP_TARGET_FLAG_PREFIXES
from .source_extractors.compile_invocation import pick_compiler_binary

if TYPE_CHECKING:
    from .build_evidence import CompileUnit

log = logging.getLogger(__name__)

_ADAPTIVECPP_SOURCE_TARGETS = {"generic", "omp", "omp.accelerated", "omp.library-only"}


def installed_adaptivecpp_driver(unit: CompileUnit) -> str | None:
    """Match a supported AdaptiveCpp action to a driver on the scanner's PATH.

    A compile database is evidence. A path from that database can identify
    an installed driver, while the scanner's PATH supplies the executable.
    """
    targets = {
        flag.partition("=")[2]
        for flag in unit.abi_relevant_flags
        if flag.startswith(ADAPTIVECPP_TARGET_FLAG_PREFIXES)
    }
    if len(targets) != 1:
        return None
    # A single recorded flag can pair generic compilation with one OpenMP flavor.
    target = targets.pop().replace("'", "").replace('"', "")
    requested = {backend.strip().lower() for backend in target.split(";")}
    if not requested <= _ADAPTIVECPP_SOURCE_TARGETS or len(requested - {"generic"}) > 1:
        return None
    recorded = pick_compiler_binary(unit, None)
    if not is_adaptivecpp_driver(recorded):
        return None
    name = Path(recorded).name
    installed = shutil.which(name)
    if installed is None:
        return None
    if recorded != name:
        try:
            if not Path(installed).samefile(recorded):
                return None
        except OSError:
            return None
    return str(Path(installed).absolute())


#: ``aarch64-linux-gnu-g++-13``: a GNU driver with its target in its name.
_CROSS_DRIVER = re.compile(
    r"([a-z0-9_]+)-(?:[\w.]+-)*linux-\w+-(?:g\+\+|gcc|c\+\+)(?:-[\d.]+)?"
)


def installed_cross_driver(unit: CompileUnit) -> str | None:
    """The GNU cross compiler of *unit*, when it builds for another processor.

    Its command line has no other sign of the processor, and with the scanner's
    own compiler the headers would be read for this machine. As above, the
    executable comes from the scanner's PATH.
    """
    name = PurePosixPath(pick_compiler_binary(unit, None)).name
    driver = _CROSS_DRIVER.fullmatch(name)
    if driver is None or driver[1] == platform.machine().lower():
        return None
    installed = shutil.which(name)
    if installed is None:
        log.warning(
            "%s built the library but is not installed: the headers are read for "
            "this machine, and layouts that depend on the processor may be wrong",
            name,
        )
        return None
    return str(Path(installed).absolute())


def resolve_driver_token(token: str, directory: str) -> str:
    """Expand ``~`` and resolve a path-bearing driver *token* against
    *directory* (P2 review, ``discussion_r3788...`` follow-up, fresh
    evidence).

    Mirrors :func:`.header_compile_context._resolve_cu_relative_path`'s treatment of every other
    redacted/relative ``CompileUnit`` path field: a compile command naming
    its compiler with a relative path (``../llvm/bin/clang-cl``) or a
    home-redacted one (``~/llvm/bin/clang-cl``, ADR-032 D7) is only
    meaningful relative to the compile unit's own ``directory`` -- not
    abicheck's own current working directory, which is what a bare
    ``shutil.which(token)``/subprocess call in
    ``abicheck.extract.compiler_driver.resolve_clang_bin`` would otherwise use. Without this,
    such a token was returned verbatim, so a genuinely executable compiler
    (from the real build's own working directory) was reported missing.

    A **bare** PATH name (``clang-cl``, no path separator at all) is left
    unchanged -- resolving it against *directory* would be wrong, since a
    bare name is looked up on ``PATH``, not relative to any directory.

    **Foreign absolute paths (Codex review, "Recognize foreign absolute
    driver paths", fresh evidence): a Windows-shaped absolute path parsed
    on POSIX (or vice versa) is not recognized as absolute by host-native
    ``Path.is_absolute()``, so it was wrongly treated as relative and
    joined onto *directory*.** L3 build evidence is not always collected on
    the same OS it is later analyzed on (a Windows compile database
    inspected from a Linux CI runner, or the reverse) -- a driver token
    such as ``C:\\LLVM\\bin\\clang-cl.exe`` contains a path separator, so it
    is not the bare-name case above, but on a POSIX host
    ``pathlib.Path(...).is_absolute()`` returns ``False`` for it (POSIX
    ``Path`` only recognizes a leading ``/`` as absolute), so it was
    prefixed with the compile unit's own ``directory`` -- corrupting
    ``gcc_path`` into a nonexistent joined path and, worse, letting two
    otherwise-identical units whose ``directory`` differs acquire different
    ``gcc_path`` signatures and spuriously raise
    ``HeaderCompileContextAmbiguousError``. The symmetric case (a POSIX
    absolute path such as ``/opt/llvm/bin/clang-cl`` analyzed on a Windows
    host, where native ``PureWindowsPath.is_absolute()`` requires a drive
    letter or UNC root and returns ``False`` for it) has the identical
    failure shape. Both are detected with host-*independent* path grammars
    -- ``PureWindowsPath(...).is_absolute()`` (drive-letter and UNC forms)
    checked first, then ``PurePosixPath(...).is_absolute()`` (a leading
    ``/``) -- ahead of the host-native fallback below, and normalized with
    the matching grammar's own ``normpath`` (``ntpath``/``posixpath``)
    rather than the host-native one, which would silently corrupt the
    other OS's separator convention. Deliberately **not** a blanket
    ``ntpath.isabs()`` check on every token: ``ntpath.isabs("/opt/llvm/bin/
    clang-cl")`` is also ``True`` (``ntpath`` accepts a bare ``/`` root as
    absolute, drive-less), which would take this branch for a genuine POSIX
    absolute path too and normalize it with backslash-flavored ``ntpath.
    normpath`` -- corrupting it. Checking the *POSIX* grammar as its own,
    second, independent branch (not "not Windows-absolute, so must be
    POSIX-absolute") is what keeps a real POSIX path routed through
    ``posixpath.normpath`` instead.

    **Normalized before returning (P2 review, "Normalize resolved driver
    paths before grouping", fresh evidence).** Two matched units in
    different build subdirectories can spell the *same* executable through
    a relative path containing ``..`` -- e.g.
    ``/project/build/a/../../tool/clang-cl`` and
    ``/project/build/b/../../tool/clang-cl`` both name
    ``/project/tool/clang-cl`` once ``..`` segments are collapsed, but
    joining each token onto its own unit ``directory`` alone (the fix this
    function already applied for a prior finding) leaves the two joined
    strings textually different -- resolving *only* the base directory does
    not, by itself, provide a canonical comparison key. Since
    :meth:`_EffectiveContextSignature.of` compares ``gcc_path`` by plain
    string equality, the two textually-different-but-equivalent paths
    grouped into two distinct signatures, raising a spurious
    ``HeaderCompileContextAmbiguousError`` for units that in fact agree on
    every ABI-relevant dimension. ``os.path.normpath`` (not ``Path.resolve()``)
    matches this module's own existing precedent: every other path
    normalization here (:func:`_resolve_cu_relative_path`,
    :func:`_context_flags`'s ``-I``/``-isystem``/``--sysroot`` rendering)
    is a lexical, symlink-blind join -- ``CompileUnit`` path fields are
    already-redacted/relative labels for *display* and *replay-command*
    purposes (a home-rooted path redacted to ``~/...``, ADR-032 D7), not
    guaranteed to exist on abicheck's own filesystem at all (a persisted
    build pack collected on a different machine), so resolving symlinks
    against a path that may not even be present locally would raise or
    silently produce nonsense -- a purely lexical normalization is safe
    either way and is exactly what this signature comparison needs (collapse
    equivalent *spellings*, not resolve real symlink targets).
    **Foreign RELATIVE driver paths (round 27 Finding 2, Codex review,
    fresh evidence).** The absolute-path fix above closes the cross-OS
    mismatch for an already-absolute foreign token, but a *relative*
    foreign-grammar token joined onto ``directory`` still used host-native
    ``pathlib.Path``/``os.path.normpath``, unchanged. That is wrong the
    identical way: for a Windows compile-unit ``directory``
    (``C:\\work\\build``) and a Windows-style relative driver token
    (``..\\llvm\\bin\\clang-cl.exe``), analyzed on a POSIX host,
    host-native ``PosixPath`` recognizes neither string's backslashes as
    separators at all -- both are treated as ONE opaque path component, so
    joining them produced the corrupted, unnormalized
    ``C:\\work\\build/..\\llvm\\bin\\clang-cl.exe`` instead of the correct
    ``C:\\work\\llvm\\bin\\clang-cl.exe``. Delegates to
    :func:`~abicheck.buildsource.source_extractors._argv.join_path_token`
    instead -- the SAME helper the ``env -C``/``PATH=`` composition already
    uses (see that module's own docstring): it chooses the join grammar
    from *directory* itself when unambiguous (``PureWindowsPath``/
    ``PurePosixPath`` are host-INDEPENDENT, unlike host-native
    ``pathlib.Path``), so a Windows ``directory`` always composes with
    ``ntpath`` and a POSIX one with ``posixpath``, regardless of which
    host is doing the analysis -- closing this the same general way the
    absolute case was closed, not with a second, narrower one-off check.
    """
    import os as _os

    from .source_extractors._argv import (
        is_absolute_path_token,
        join_path_token,
        normalize_path_token,
    )

    expanded = _os.path.expanduser(token)
    if "/" not in expanded and "\\" not in expanded:
        return expanded
    if is_absolute_path_token(expanded):
        # A token already absolute in ITS OWN grammar (Windows drive/UNC,
        # or POSIX-rooted) must never be joined onto `directory` a second
        # time, and must be normalized with that same grammar rather than
        # the host's -- see `is_absolute_path_token`/`normalize_path_token`
        # docstrings (Codex review, "Recognize foreign absolute driver
        # paths", fresh evidence).
        return normalize_path_token(expanded)
    # A genuinely *relative* token: join it onto `directory` (when present)
    # using THAT PAIR's own grammar, not the host's -- see this function's
    # own "Foreign RELATIVE driver paths" note above (round 27 Finding 2).
    if not directory:
        return _os.path.normpath(expanded)
    return join_path_token(_os.path.expanduser(directory), expanded)
