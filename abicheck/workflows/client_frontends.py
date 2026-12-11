# SPDX-License-Identifier: Apache-2.0
"""Resolve each client's per-library header profile and check its frontend.

``capture-baselines``, ``compare-clients`` and ``prepare-frontends`` all
call :func:`resolve_client_libraries`, so the profile a library is captured
under is the profile it is compared under. :func:`check_client_frontends`
runs before any capture or comparison: a missing compiler (e.g. no ``icpx``
for a SYCL profile) or a missing/incompatible native GCC plugin is reported
with the client, library, compiler and missing dependency, never discovered
hours into a release analysis.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from ..compile_context import CompileContext
from ..deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from ..errors import SnapshotError
from .client_matrix import ClientProfile

#: ``ast_producer`` values a frontend actually records. Native GCC writes
#: ``gcc-experimental``; ``auto``/``hybrid`` accept any recorded producer.
FRONTEND_PRODUCERS: dict[str, frozenset[str]] = {
    "gcc": frozenset({"gcc-experimental", "gcc"}),
    "castxml": frozenset({"castxml"}),
    "clang": frozenset({"clang"}),
}


class ClientFrontendError(RuntimeError):
    """A client's selected frontend cannot run in this environment."""


@dataclass(frozen=True)
class ResolvedLibrary:
    library: str
    assigned_profile: str
    profile: str
    context: CompileContext
    headers: tuple[str, ...]
    includes: tuple[str, ...]

    @property
    def native_gcc(self) -> bool:
        return self.context.frontend == "gcc"

    @property
    def compiler(self) -> str | None:
        if self.context.gcc_path:
            return self.context.gcc_path
        if not self.native_gcc:
            return None
        # Same spelling the GCC backend runs for C++ (prefix + "g++").
        return (self.context.gcc_prefix or "") + "g++"


def resolve_client_libraries(client: ClientProfile) -> dict[str, ResolvedLibrary]:
    """``{library: ResolvedLibrary}`` for *client*'s ``release.libraries``."""
    from ..buildsource.run_plan_profile_fields import release_header_profiles
    from .bundle_facts_library_overrides import (
        BundleFactsLibraryOverridesError,
        header_profile_context,
    )
    from .extraction import load_build_config
    from .release_profile_selection import (
        ProfileSelectionError,
        select_release_profiles,
    )

    config = load_build_config(client.config)
    if not config.release_libraries:
        return {}
    try:
        selected = select_release_profiles(
            config.release_libraries, dict(client.profile_map)
        )
    except ProfileSelectionError as exc:
        raise BundleFactsLibraryOverridesError(str(exc)) from exc
    profiles = release_header_profiles(client.config) if selected else {}
    # The workers pass the config's own resolved compile context as the base
    # every profile applies to (the dump gets ``--config`` explicitly); resolve
    # the same base here so compiler, prefix, options and sysroot match.
    from .compile_config import resolve_compile_context

    base, _ = resolve_compile_context(
        sysroot=None,
        nostdinc=False,
        header_backend="auto",
        includes=(),
        build_config=client.config,
        config_explicit=True,
    )
    resolved = {}
    for library, spec in sorted(config.release_libraries.items()):
        assigned, profile = selected.get(library, ("", ""))
        context = (
            header_profile_context(
                profile,
                profiles,
                config.release_bindings,
                explicit=True,
                library=f"{client.name}: {library}",
                base_compile=base,
            )
            if profile
            else base
        )
        resolved[library] = ResolvedLibrary(
            library,
            assigned,
            profile,
            context,
            tuple(str(h) for h in spec.get("headers") or ()),
            tuple(str(i) for i in spec.get("includes") or ()),
        )
    return resolved


def check_client_frontends(
    clients: Iterable[ClientProfile], *, build_gcc_plugin: bool = False
) -> dict[str, Path]:
    """Fail before analysis when a selected frontend cannot run.

    Returns ``{gcc compiler: plugin path}`` for every native GCC compiler the
    matrix selects (empty when no profile uses native GCC, so a CastXML /
    Clang / SYCL matrix never needs a GCC plugin).
    """
    plugins: dict[str, Path] = {}
    for client in clients:
        for item in resolve_client_libraries(client).values():
            compiler = item.compiler
            if compiler is None:
                continue
            where = (
                f"client {client.name}, library {item.library}, profile {item.profile}"
            )
            if shutil.which(compiler) is None:
                raise ClientFrontendError(
                    f"{where}: compiler {compiler!r} is not on PATH"
                )
            if item.native_gcc and compiler not in plugins:
                try:
                    plugins[compiler] = ensure_gcc_plugin(
                        compiler, build=build_gcc_plugin
                    )
                except SnapshotError as exc:
                    raise ClientFrontendError(f"{where}: {exc}") from exc
    return plugins


def gcc_plugin_dev_package(compiler: str) -> str:
    """The Debian/Ubuntu package with *compiler*'s plugin headers."""
    from ..extract.headers.gcc.discovery import compiler_output

    major = compiler_output(compiler, "-dumpversion").split(".")[0]
    return f"gcc-{major}-plugin-dev"


def ensure_gcc_plugin(compiler: str, *, build: bool = False) -> Path:
    """Locate (or with *build*, build) *compiler*'s C++ fact plugin and prove
    it loads in that exact GCC. Raises :class:`SnapshotError` naming the
    compiler and the missing dependency."""
    from ..extract.headers.gcc.build import build_plugin
    from ..extract.headers.gcc.discovery import (
        cache_directory,
        compiler_output,
        find_plugin,
        resolve_compiler,
    )

    resolved = resolve_compiler(compiler)
    try:
        plugin: Path | None = find_plugin(resolved, "c++")
    except SnapshotError:
        # A missing plugin may be built, but an invalid ABICHECK_GCC_PLUGIN
        # override may not be built around: extraction would select it again.
        if not build or os.environ.get("ABICHECK_GCC_PLUGIN"):
            raise
        plugin = None
    if plugin is not None:
        try:
            _probe_plugin(resolved, plugin)
            return plugin
        except SnapshotError as exc:
            # An installed plugin that does not load in this GCC is a rebuild
            # candidate when building is allowed; otherwise it is the error.
            # An ABICHECK_GCC_PLUGIN override is never rebuilt around: the
            # extractor would select it again, so it stays the error.
            if not build:
                raise
            if os.environ.get("ABICHECK_GCC_PLUGIN"):
                raise SnapshotError(
                    f"{exc}; ABICHECK_GCC_PLUGIN selects this plugin, so a "
                    "rebuild would not be used: unset it or point it at a "
                    f"plugin built for {compiler}"
                ) from exc
    include = Path(compiler_output(resolved, "-print-file-name=plugin")) / "include"
    if not (include / "gcc-plugin.h").is_file():
        raise SnapshotError(
            f"GCC plugin headers for {compiler} are missing at {include} "
            f"(install {gcc_plugin_dev_package(resolved)})"
        )
    target = cache_directory(resolved)
    target.mkdir(parents=True, exist_ok=True)
    build_plugin(resolved, include, target, "gcc_facts.so", [])
    build_plugin(resolved, include, target, "gcc_cpp_facts.so", ["-DGCC_CPP"])
    # Probe the plugin just built, not whatever discovery prefers (an
    # ABICHECK_GCC_PLUGIN override would still win there).
    rebuilt = target / "gcc_cpp_facts.so"
    _probe_plugin(resolved, rebuilt)
    return rebuilt


def _probe_plugin(compiler: str, plugin: Path) -> None:
    base = plugin.name.removesuffix(".so")
    with tempfile.TemporaryDirectory(prefix="abicheck-gcc-probe-") as tmp:
        output = Path(tmp) / "facts.jsonl"
        source = Path(tmp) / "probe.cpp"
        source.write_text("int abicheck_probe;\n", encoding="utf-8")
        try:
            result = run_bounded(
                [
                    compiler,
                    f"-fplugin={plugin}",
                    f"-fplugin-arg-{base}-output={output}",
                    "-fsyntax-only",
                    str(source),
                ],
                timeout=PROBE_HANG_TIMEOUT_S,
                capture_output=True,
                text=True,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SnapshotError(f"Cannot probe GCC plugin {plugin}: {exc}") from exc
        if result.returncode or not output.is_file():
            detail = (result.stderr or "").strip().splitlines()
            raise SnapshotError(
                f"GCC plugin {plugin} is incompatible with {compiler}"
                + (f": {detail[-1]}" if detail else "")
            )
