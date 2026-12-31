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

"""Clang observation cache behavior when dependencies and parse scope change."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from _clang_ast_cache_isolation import _isolate_ast_cache, _reset_ast_memo

from abicheck.dumper_clang_errors import run_clang_ast
from abicheck.extract import header_surface
from abicheck.extract.builtin_abi import BuiltinAbi
from abicheck.extract.dependency_exclusion import dependency_exclusion_scope
from abicheck.extract.extraction_limitations import EXTRACTION_LIMITATIONS_KEY
from abicheck.extract.header_surface import observe, parse_header_ast_fields
from abicheck.extract.headers.backend_protocol import HeaderParseRequest
from abicheck.extract.headers.clang import backend as clang_backend
from abicheck.extract.headers.clang.backend import ClangBackend
from abicheck.extract.headers.clang.enum_probe import _PREFIX
from abicheck.extract.headers.clang.explicit_instantiation import (
    EXPLICIT_INSTANTIATION_GAP,
)
from abicheck.storage.ast_cache_location import backend_cache_dir
from abicheck.storage.header_ast_cache import ast_acquisition_scope
from abicheck.storage.header_observation_cache import _CACHE_BACKEND

pytestmark = pytest.mark.skipif(shutil.which("clang") is None, reason="needs clang")


@pytest.fixture
def available_builtin_layout(monkeypatch: pytest.MonkeyPatch) -> None:
    layout = BuiltinAbi(plain_char_unsigned=False, layout={"int": (32, 32)})
    monkeypatch.setattr(clang_backend, "probe_builtin_abi", lambda *_args: layout)


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="needs Linux toolchain")
def test_clang_observation_does_not_store_missing_builtin_layout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_ast_cache(monkeypatch, tmp_path)
    _reset_ast_memo()
    header = tmp_path / "api.h"
    header.write_text("int public_api(int value);\n", encoding="utf-8")
    request = HeaderParseRequest(headers=[header], extra_includes=[], lang="c")
    backend = ClangBackend()
    layout = BuiltinAbi(plain_char_unsigned=False, layout={"int": (32, 32)})
    evidence: BuiltinAbi | None = None
    monkeypatch.setattr(clang_backend, "probe_builtin_abi", lambda *_args: evidence)

    def builtin_fact():
        surface = header_surface.observe(backend.parse(request), producer=backend.name)
        (decl,) = surface.fields.functions
        return decl.return_type_abi_fact

    assert builtin_fact() is None
    assert not list(backend_cache_dir(_CACHE_BACKEND).glob("*.pickle"))
    evidence = layout
    recovered = builtin_fact()
    assert recovered is not None and recovered.is_present
    assert builtin_fact() == recovered


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="needs Linux toolchain")
@pytest.mark.usefixtures("available_builtin_layout")
def test_clang_observation_reuses_template_facts_after_an_ast_reload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_ast_cache(monkeypatch, tmp_path)
    _reset_ast_memo()
    header = tmp_path / "api.hpp"
    header.write_text(
        "template <class T> T api(T value);\nextern template int api<int>(int);\n",
        encoding="utf-8",
    )
    request = HeaderParseRequest(headers=[header], extra_includes=[], lang="c++")
    backend = ClangBackend()
    reads = 0
    normalize = header_surface._normalized

    def count_reads(parser, producer):
        nonlocal reads
        reads += 1
        return normalize(parser, producer)

    monkeypatch.setattr(header_surface, "_normalized", count_reads)
    first_parser = backend.parse(request)
    cold = header_surface.observe(first_parser, producer=backend.name)
    assert first_parser.explicit_instantiations
    _reset_ast_memo()
    second_parser = backend.parse(request)
    assert second_parser._root is not first_parser._root
    warm = header_surface.observe(second_parser, producer=backend.name)
    assert warm.fields == cold.fields
    assert reads == 1


@pytest.mark.skipif(sys.platform != "linux", reason="needs Linux headers")
def test_header_observation_keeps_the_dependency_scope_in_its_cache_key(
    tmp_path: Path,
) -> None:
    stdlib = Path("/usr/include/stdlib.h")
    if not stdlib.is_file():
        pytest.skip("needs a system stdlib.h")

    header = tmp_path / "api.h"
    header.write_text("#include <stdlib.h>\nint public_api(void);\n", encoding="utf-8")
    request = HeaderParseRequest(
        headers=[header],
        extra_includes=[],
        lang="c",
        no_binary_evidence=True,
    )
    backend = ClangBackend()

    def observed_names(roots: list[Path]) -> set[str]:
        with dependency_exclusion_scope(roots):
            fields = parse_header_ast_fields(
                backend.parse(request), producer=backend.name
            )
        return {function.name for function in fields.functions}

    with ast_acquisition_scope():
        assert observed_names([header]) == {"public_api"}
        with_system_header = observed_names([header, stdlib])
        assert {"public_api", "malloc"} <= with_system_header
        assert observed_names([header]) == {"public_api"}
    assert observed_names([header, stdlib]) == with_system_header


@pytest.mark.skipif(sys.platform != "linux", reason="needs Linux headers")
def test_header_observation_recovers_when_a_guarded_header_is_fixed(
    tmp_path: Path,
) -> None:
    public = tmp_path / "api.h"
    guarded = tmp_path / "guarded.h"
    config = tmp_path / "config.h"
    public.write_text("int public_api(void);\n", encoding="utf-8")
    guarded.write_text(
        '#include "config.h"\n'
        '#ifndef API_ENABLED\n#error "do not include this header directly"\n#endif\n'
        "int recovered_api(void);\n",
        encoding="utf-8",
    )
    config.write_text("/* API is disabled until configured. */\n", encoding="utf-8")
    request = HeaderParseRequest(
        headers=[public, guarded], extra_includes=[], lang="c", no_binary_evidence=True
    )
    backend = ClangBackend()

    def observed_names() -> set[str]:
        with ast_acquisition_scope():
            fields = parse_header_ast_fields(
                backend.parse(request), producer=backend.name
            )
        return {function.name for function in fields.functions}

    assert observed_names() == {"public_api"}
    config.write_text("#define API_ENABLED 1\n", encoding="utf-8")
    assert observed_names() == {"public_api", "recovered_api"}


@pytest.mark.integration
@pytest.mark.parametrize("failure", ["exit", "missing-output", "exception"])
@pytest.mark.usefixtures("available_builtin_layout")
def test_clang_observation_retries_an_unavailable_enum_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    _isolate_ast_cache(monkeypatch, tmp_path)
    _reset_ast_memo()
    header = tmp_path / "api.h"
    header.write_text("enum Mode { MODE_A, MODE_B = 4 };\n", encoding="utf-8")
    request = HeaderParseRequest(
        headers=[header],
        extra_includes=[header.parent],
        lang="c",
        public_header_paths=[str(header)],
    )
    probes = 0

    def run_with_unavailable_probe(
        cmd: list[str], **kwargs
    ) -> subprocess.CompletedProcess[str]:
        nonlocal probes
        if _PREFIX in cmd:
            probes += 1
            if probes == 1:
                if failure == "exception":
                    raise OSError("enum probe unavailable")
                return subprocess.CompletedProcess(cmd, int(failure == "exit"), "", "")
        return run_clang_ast(cmd, **kwargs)

    backend = ClangBackend(runner=run_with_unavailable_probe)
    with ast_acquisition_scope():
        parser = backend.parse(request)
        first = observe(parser, producer=backend.name)
        second = observe(parser, producer=backend.name)
        third = observe(backend.parse(request), producer=backend.name)
    assert first.fields.enums[0].underlying_type == "?"
    assert second.fields.enums[0].underlying_type != "?"
    assert third.fields is second.fields

    with ast_acquisition_scope():
        disk_hit = observe(backend.parse(request), producer=backend.name)
    assert disk_hit.fields.enums == second.fields.enums
    assert probes == 2


@pytest.mark.usefixtures("available_builtin_layout")
def test_clang_observation_clears_an_explicit_instantiation_gap_after_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_ast_cache(monkeypatch, tmp_path)
    _reset_ast_memo()
    header = tmp_path / "api.hpp"
    header.write_text(
        "template <class T> T api(T value);\nextern template int api<int>(int);\n",
        encoding="utf-8",
    )
    request = HeaderParseRequest(headers=[header], extra_includes=[], lang="c++")
    text_passes = 0

    def run_with_failed_text_pass(
        cmd: list[str], **kwargs
    ) -> subprocess.CompletedProcess[str]:
        nonlocal text_passes
        if "-ast-dump" in cmd:
            text_passes += 1
            if text_passes == 1:
                return subprocess.CompletedProcess(cmd, 1, "", "")
        return run_clang_ast(cmd, **kwargs)

    backend = ClangBackend(runner=run_with_failed_text_pass)
    parser = backend.parse(request)
    unavailable = observe(parser, producer=backend.name)
    recovered = observe(parser, producer=backend.name)
    warm = observe(backend.parse(request), producer=backend.name)

    def limitations(surface):
        return (surface.fields.extraction_provenance or {}).get(
            EXTRACTION_LIMITATIONS_KEY, ()
        )

    assert EXPLICIT_INSTANTIATION_GAP in limitations(unavailable)
    assert EXPLICIT_INSTANTIATION_GAP not in limitations(recovered)
    assert warm.fields == recovered.fields
    assert text_passes == 2


@pytest.mark.usefixtures("available_builtin_layout")
def test_clang_observation_reuses_public_enum_evidence_with_a_private_enum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_ast_cache(monkeypatch, tmp_path)
    _reset_ast_memo()
    header = tmp_path / "api.hpp"
    header.write_text(
        "class Detail { enum Hidden { INTERNAL }; };\nenum Mode { MODE_A, MODE_B };\n",
        encoding="utf-8",
    )
    request = HeaderParseRequest(headers=[header], extra_includes=[], lang="c++")
    enum_probe_exits = []

    def track_enum_probe(cmd: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
        result = run_clang_ast(cmd, **kwargs)
        if _PREFIX in cmd:
            enum_probe_exits.append(result.returncode)
        return result

    backend = ClangBackend(runner=track_enum_probe)
    cold = observe(backend.parse(request), producer=backend.name)
    warm = observe(backend.parse(request), producer=backend.name)

    assert (
        next(enum for enum in cold.fields.enums if enum.name == "Mode").underlying_type
        != "?"
    )
    assert warm.fields.enums == cold.fields.enums
    assert enum_probe_exits == [1]
