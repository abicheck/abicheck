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
import sys
from pathlib import Path

import pytest

from abicheck.extract.dependency_exclusion import dependency_exclusion_scope
from abicheck.extract.header_surface import parse_header_ast_fields
from abicheck.extract.headers.backend_protocol import HeaderParseRequest
from abicheck.extract.headers.clang.backend import ClangBackend
from abicheck.storage.header_ast_cache import ast_acquisition_scope

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("clang") is None,
    reason="requires clang on Linux",
)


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
