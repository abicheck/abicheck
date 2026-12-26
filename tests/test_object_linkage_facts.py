"""Facts of a variable that follow from its language linkage and its scope."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from abicheck.buildsource.export_obligation_linkage import is_internal_object
from abicheck.model import Variable
from abicheck.model.identity import (
    Anonymous,
    EntityId,
    EntityKind,
    InlineNamespace,
    Namespace,
    Record,
)
from tests.test_source_names_integration import build, compare

#: Where the object is declared: CastXML writes ``_Z4lane`` for an ``extern
#: "C"`` one in every scope, which is no symbol of any library.
PLACES = {
    "global": "{}",
    "extern_c": 'extern "C" {{ {} }}',
    "extern_c_in_namespace": 'namespace n {{ extern "C" {{ {} }} }}',
    "namespace": "namespace n {{ {} }}",
    "inline_namespace": "namespace n {{ inline namespace v1 {{ {} }} }}",
}
TYPES = {"array": "int lane[4]", "scalar": "int lane", "pointer": "char *lane"}


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("kind", TYPES)
def test_a_raised_alignment_is_read_in_every_scope(
    tmp_path: Path, kind: str, place: str, frontend: str
) -> None:
    for side, bytes_ in (("old", 16), ("new", 64)):
        where = tmp_path / side
        where.mkdir()
        spec = f"__attribute__((aligned({bytes_})))"
        around = PLACES[place]
        (where / "api.h").write_text(around.format(f"extern {TYPES[kind]} {spec};"))
        build(where, around.format(f"{TYPES[kind]} {spec};"))
    assert "var_alignment_changed" in compare(tmp_path, frontend=frontend)


def _entity(*scope: object) -> EntityId:
    return EntityId(scope=scope, kind=EntityKind.VARIABLE, leaf_name="x")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("scope", "internal"),
    [
        ((), True),
        ((Namespace("n"),), True),
        ((Namespace("n"), InlineNamespace("v1")), True),
        ((Anonymous("namespace", 0),), True),
        ((Record("S"),), False),
        ((Namespace("n"), Record("S")), False),
    ],
)
def test_static_is_internal_outside_a_class_only(
    scope: tuple[object, ...], internal: bool
) -> None:
    """[basic.link]/3 against [class.static.data]/5."""
    shared = Variable(name="x", mangled="x", type="int", entity_id=_entity(*scope))
    own = Variable(
        name="x", mangled="x", type="int", is_static=True, entity_id=_entity(*scope)
    )
    assert is_internal_object(own) is internal
    assert not is_internal_object(shared)
