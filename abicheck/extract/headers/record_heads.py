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
"""The start of a record definition, as a text scan of a header sees it."""

from __future__ import annotations

import re

__all__ = ["PARENS", "RECORD_OPEN"]

#: A balanced group.
PARENS = r"\([^()]*\)"
for _ in range(4):  # ``__attribute__((aligned(sizeof(int))))`` is four deep.
    PARENS = rf"\((?:[^()]|{PARENS})*\)"

#: ``struct Name``: the keyword and the name. Export and alignment macros may
#: stand before the name: ``struct API alignas(64) Name final``. A qualified name
#: (``struct Outer::Inner``) does not match, the scan cannot place it.
RECORD_OPEN = re.compile(
    rf"\b(struct|class|union)\s+(?:[A-Za-z_]\w*(?:\s*{PARENS})?\s+(?!final\b))*"
    r"([A-Za-z_]\w*)\b(?!\s*::)"
)
