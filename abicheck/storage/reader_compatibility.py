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

"""Whether this build may read a stored package, and why not (ADR-062 D2).

The one decision point for a package's version axes. It compares what the
package states (parsed by :mod:`.storage_versions`) with this build's own
axes, and answers with a :class:`ReaderCompatibility`. Generation drift is
reported as readable-but-different, never refused: a stored baseline stays
readable across a resolver or extractor correction, and the consumer must be
able to see that its derived results may differ.
"""

from __future__ import annotations

from dataclasses import dataclass

from .generation_ledger import (
    EXTRACTOR_GENERATION,
    RESOLVER_GENERATION,
    SOURCE_GENERATION,
    UNSTATED_GENERATION,
)
from .guards import instance_of as _instance_of
from .storage_versions import (
    COMPARISON_CONTRACT_VERSION,
    PACKAGE_FORMAT_VERSION,
    UNSTATED_VERSION,
    StorageVersions,
    stated_count,
    stated_version,
)

__all__ = [
    "GENERATION_DRIFT_NOTICE_MARKER",
    "ReaderCompatibility",
    "check_reader_compatibility",
    "reader_generation_compatibility",
]

#: Substring every generation-drift notice carries, so a consumer can filter
#: ``coverage_warnings`` for it.
GENERATION_DRIFT_NOTICE_MARKER = "produced under different"


@dataclass(frozen=True)
class ReaderCompatibility:
    """Whether this build may read a package, and what it must say if not.

    Carries a ``reason`` even when compatible, so a caller rendering a
    diagnostic never has to reconstruct one — and so the "readable but
    produced by different semantics" case can explain itself, which is the
    case a bare boolean cannot express.
    """

    readable: bool
    reason: str = ""
    #: True when the package is readable but was produced under different
    #: extraction/resolution semantics, so a *derived* answer (a rebuilt
    #: resolution graph, a reachability walk) may differ from the one the
    #: package's own producer would have computed. Readable, not equivalent.
    semantics_differ: bool = False


def check_reader_compatibility(
    versions: StorageVersions,
    *,
    reader_extractor_generation: int | None = None,
    reader_resolver_generation: int | None = None,
    reader_source_generation: int | None = None,
) -> ReaderCompatibility:
    """Decide whether this build may read a package, per ADR-062 D2.

    Both fail-closed axes are re-validated here through the same
    :func:`stated_version` rule ``from_dict`` applies, rather than being
    compared as given. ``StorageVersions`` is public and constructible
    directly, so a loader or migration adapter that builds one without going
    through ``from_dict`` hands this function whatever it was given — and two
    successive review rounds found the guard here failing open on exactly
    that path. First a negative version, which is neither equal to the
    sentinel nor newer than supported; comparing ``<= UNSTATED_VERSION``
    instead of ``==`` closed that one but not the class, because the
    remaining malformed shapes are not *ordered* the way that fix assumed:
    ``0.5`` is greater than the sentinel and not greater than the supported
    version, so it read as compatible; ``True`` is ``1`` under comparison, so
    it was accepted as v1; and a string raised ``TypeError`` out of the
    comparison itself instead of failing closed (Codex review).

    Sharing one rule with the sanitizer is the point rather than an
    optimization: a second, differently-spelled notion of "a usable version"
    at the decision point is what let these three diverge from the one
    ``stated_version`` already stated. The sanitizer and the decision point
    must each be safe on their own, and they must agree on what safe means.

    Two axes fail closed and the rest do not, which is the whole point of
    splitting them:

    * a newer ``package_format_version`` means the container itself may hold
      structures this reader cannot locate;
    * a newer ``comparison_contract_version`` means comparing without
      understanding the change could produce a *wrong verdict*.

    A newer ``extractor_generation``/``resolver_generation`` is reported as
    ``semantics_differ`` rather than refused. A stored baseline stays
    readable across a resolver correction — provider selection, alias
    normalization, symbol-version handling and reachability have each been
    corrected over time — but a graph *derived* from it under today's
    semantics is not necessarily the answer its original producer would have
    given, and a consumer that cares must be able to see that rather than
    have the package silently refused or silently reinterpreted.

    The record is checked before it is read. This is the package's one
    public decision point, so an untyped loader or migration adapter handing
    it a parsed mapping used to leak `AttributeError` from the first
    attribute access — which is neither arm of the `TypeError`/`ValueError`
    pair this package documents as "the package is malformed", so a caller
    separating a corrupt package from a broken reader read it as the second
    (Codex review). The malformed *contents* of a real record still degrade
    rather than raise; it is the record itself that must be one.
    """
    _instance_of(versions, StorageVersions, "versions")
    package_format = stated_version(versions.package_format_version)
    comparison_contract = stated_version(versions.comparison_contract_version)
    if package_format > PACKAGE_FORMAT_VERSION:
        return ReaderCompatibility(
            readable=False,
            reason=(
                f"package format v{package_format} is newer than "
                f"this build's v{PACKAGE_FORMAT_VERSION}; upgrade abicheck to read it"
            ),
        )
    if package_format <= UNSTATED_VERSION:
        return ReaderCompatibility(
            readable=False,
            reason=(
                "package does not state a usable package format version, so its "
                "layout is unknown; this reader may not locate its structures"
            ),
        )
    if comparison_contract <= UNSTATED_VERSION:
        return ReaderCompatibility(
            readable=False,
            reason=(
                "package does not state a usable comparison contract version, so "
                "its comparison semantics are unknown; comparing against it could "
                "produce a wrong verdict"
            ),
        )
    if comparison_contract > COMPARISON_CONTRACT_VERSION:
        return ReaderCompatibility(
            readable=False,
            reason=(
                f"comparison contract v{comparison_contract} is newer "
                f"than this build's v{COMPARISON_CONTRACT_VERSION}; comparing without "
                "it could produce a wrong verdict"
            ),
        )
    # `stated_count` on the package's own value, because that is what both
    # doors of the document already apply: a directly-constructed
    # `extractor_generation="1"` compared raw here and reported drift against
    # a reader generation of `0`, while the *same object after its documented
    # round trip* reported none — so whether a rebuild was advised depended on
    # whether it had been serialized first (Codex review). A decision reading
    # a field must read the same value the format stores.
    drifted = [
        (name, stated_count(reader_value), package_value)
        for name, reader_value, package_value in (
            (
                "extractor",
                reader_extractor_generation,
                stated_count(versions.extractor_generation),
            ),
            (
                "resolver",
                reader_resolver_generation,
                stated_count(versions.resolver_generation),
            ),
            (
                "source",
                reader_source_generation,
                stated_count(versions.source_generation),
            ),
        )
        # A package that never recorded a generation (`0`, a legacy writer)
        # is unknown, not drifted: claiming a difference would be a guess.
        if reader_value is not None
        and package_value != UNSTATED_GENERATION
        and package_value != stated_count(reader_value)
    ]
    if drifted:
        details = ", ".join(
            f"{name} {stated} vs this build's {reader}"
            for name, reader, stated in drifted
        )
        return ReaderCompatibility(
            readable=True,
            semantics_differ=True,
            reason=(
                f"package was {GENERATION_DRIFT_NOTICE_MARKER} "
                f"{'/'.join(name for name, _, _ in drifted)} semantics ({details}); "
                "derived results may differ from the original producer's"
            ),
        )
    return ReaderCompatibility(readable=True)


def reader_generation_compatibility(versions: StorageVersions) -> ReaderCompatibility:
    """:func:`check_reader_compatibility` as *this build* reads a package:
    with its own :data:`EXTRACTOR_GENERATION`/:data:`RESOLVER_GENERATION`.

    The one call every production reader makes, so no reader can forget to
    state its generations and silently skip ADR-062 D2's drift report.
    """
    return check_reader_compatibility(
        versions,
        reader_extractor_generation=EXTRACTOR_GENERATION,
        reader_resolver_generation=RESOLVER_GENERATION,
        reader_source_generation=SOURCE_GENERATION,
    )
