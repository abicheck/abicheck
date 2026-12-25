"""The seeds of the common library edits and what the space model reads of them."""

from __future__ import annotations

from abiforge.model.common_c import C_COMMON, C_VERSIONS
from abiforge.model.common_cxx import CXX_COMMON
from abiforge.model.common_edits import Seed, Step
from abiforge.model.common_std import CXX_COMMON_BODY, CXX_COMMON_STD

COMMON_SEEDS: tuple[Seed, ...] = (
    C_COMMON,
    C_VERSIONS,
    CXX_COMMON,
    CXX_COMMON_STD,
    CXX_COMMON_BODY,
)
GATES: tuple[str, ...] = tuple(s.gate for s in COMMON_SEEDS)
#: Every step with the seed that holds it.
STEPS: dict[str, tuple[Seed, Step]] = {
    step.name: (seed, step) for seed in COMMON_SEEDS for step in seed.steps
}


def step_constructs(step: Step) -> tuple[str, ...]:
    """The constructs a step edits: as declared, else its edit classes' own."""
    return step.constructs or tuple(
        dict.fromkeys(c.split("/", 1)[0] for c in step.edit_classes)
    )


#: role -> construct. A library that passes standard types cannot be built with
#: the flags ``std::string`` rules out, so its roles carry that construct.
CONSTRUCTS: dict[str, str] = {
    role: "std_string" if seed is CXX_COMMON_STD else step_constructs(step)[0]
    for seed in COMMON_SEEDS
    for role, step in seed.fixtures().items()
}
