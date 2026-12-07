"""Bound GCC x86-64 floating-point startup objects and their placement."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, permutations, product

PRECISIONS = ("-mpc32", "-mpc64", "-mpc80")
UNSUPPORTED_NEGATIVES = ("-mno-pc32", "-mno-pc64", "-mno-pc80")
DAZ = "-mdaz-ftz"
NO_DAZ = "-mno-daz-ftz"
FAST = "-ffast-math"
NO_FAST = "-fno-fast-math"
UNSAFE = "-funsafe-math-optimizations"
NO_UNSAFE = "-fno-unsafe-math-optimizations"
OFAST = "-Ofast"
O2 = "-O2"
NO_START = "-nostartfiles"
FAST_OBJECT = "crtfastmath.o"
PRECISION_OBJECTS = tuple(f"crtprec{flag[4:]}.o" for flag in PRECISIONS)
START_OBJECTS = (FAST_OBJECT, *PRECISION_OBJECTS)
_CONTROL_WORD = {
    PRECISION_OBJECTS[0]: 0,
    PRECISION_OBJECTS[1]: 2,
    PRECISION_OBJECTS[2]: 3,
}


def driver_selectors(flags: tuple[str, ...]) -> dict[str, object]:
    def last(options: tuple[str, ...]) -> str:
        return next((flag for flag in reversed(flags) if flag in options), "")

    return {
        "precision_selectors": tuple(flag for flag in PRECISIONS if flag in flags),
        "denormal_selector": last((DAZ, NO_DAZ)),
        "fast_math_selector": last((FAST, NO_FAST)),
        "unsafe_math_selector": last((UNSAFE, NO_UNSAFE)),
        "optimization_selector": last((OFAST, O2)),
        "omit_start_files": NO_START in flags,
    }


def startup_objects(flags: tuple[str, ...], *, shared: bool) -> tuple[str, ...]:
    if NO_START in flags:
        return ()
    options = driver_selectors(flags)
    daz = options["denormal_selector"]
    automatic = not shared and (
        options["fast_math_selector"] == FAST
        or options["unsafe_math_selector"] == UNSAFE
        or options["optimization_selector"] == OFAST
    )
    fastmath = daz == DAZ or (not daz and automatic)
    precision = tuple(
        obj
        for flag, obj in zip(PRECISIONS, PRECISION_OBJECTS, strict=True)
        if flag in flags
    )
    return ((FAST_OBJECT,) if fastmath else ()) + precision


@dataclass(frozen=True)
class Profile:
    provider: tuple[str, ...] = ()
    executable: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return "/".join(
            "+".join(flags) or "default" for flags in (self.provider, self.executable)
        )

    @property
    def provider_objects(self) -> tuple[str, ...]:
        return startup_objects(self.provider, shared=True)

    @property
    def executable_objects(self) -> tuple[str, ...]:
        return startup_objects(self.executable, shared=False)

    @property
    def expected_state(self) -> tuple[int, bool]:
        ordered = (*self.provider_objects, *self.executable_objects)
        precision = next(
            (_CONTROL_WORD[obj] for obj in reversed(ordered) if obj in _CONTROL_WORD), 3
        )
        return precision, FAST_OBJECT in ordered

    @property
    def artifact_key(self) -> tuple[object, ...]:
        return (
            NO_START in self.provider,
            self.provider_objects,
            self.executable_objects,
        )

    @property
    def joint_key(self) -> tuple[object, ...]:
        return (
            *self.artifact_key,
            tuple(driver_selectors(self.provider).items()),
            tuple(driver_selectors(self.executable).items()),
        )


_PRECISION_ORDERS = (
    *(order for size in range(4) for order in permutations(PRECISIONS, size)),
    *((flag, flag) for flag in PRECISIONS),
    (PRECISIONS[0], PRECISIONS[1], PRECISIONS[0]),
    (PRECISIONS[1], PRECISIONS[2], PRECISIONS[1]),
    (PRECISIONS[2], PRECISIONS[0], PRECISIONS[2]),
)
_PRECISION_SUBSETS = tuple(
    subset for size in range(4) for subset in combinations(PRECISIONS, size)
)
_STARTUP_CONTEXTS = (
    (),
    (DAZ,),
    (NO_DAZ,),
    (FAST,),
    (UNSAFE,),
    (OFAST,),
    (FAST, NO_DAZ),
    (FAST, NO_UNSAFE),
    (UNSAFE, NO_FAST),
)
_COMPILER_GRID = tuple(
    tuple(flag for flag in flags if flag)
    for flags in product(
        ("", DAZ, NO_DAZ), ("", FAST, NO_FAST), ("", UNSAFE, NO_UNSAFE), ("", OFAST, O2)
    )
)
_ORDERED_TOGGLES = (
    *(
        order
        for flags in ((DAZ, NO_DAZ), (FAST, NO_FAST), (UNSAFE, NO_UNSAFE), (OFAST, O2))
        for order in permutations(flags)
    ),
    (NO_DAZ, FAST),
    (NO_DAZ, UNSAFE),
    (OFAST, NO_FAST),
    (NO_FAST, OFAST),
    (NO_UNSAFE, FAST),
    (NO_FAST, UNSAFE),
    (DAZ, NO_DAZ, UNSAFE),
    (NO_DAZ, DAZ, NO_UNSAFE),
    (FAST, NO_FAST, UNSAFE),
    (FAST, NO_FAST, NO_UNSAFE),
)
_ROLE_FLAGS = (
    *(prec + rest for prec, rest in product(_PRECISION_ORDERS, _STARTUP_CONTEXTS)),
    *_COMPILER_GRID,
    *_ORDERED_TOGGLES,
)
_CROSS_FLAGS = (
    ((), ()),
    ((DAZ,), (NO_DAZ,)),
    ((NO_DAZ,), (FAST,)),
    ((DAZ,), (FAST,)),
)
PROFILES = tuple(
    dict.fromkeys(
        (
            *(
                profile
                for flags in _ROLE_FLAGS
                for profile in (Profile(flags), Profile(executable=flags))
            ),
            *(
                Profile(left + provider_fp, right + client_fp)
                for left, right, (provider_fp, client_fp) in product(
                    _PRECISION_SUBSETS,
                    _PRECISION_SUBSETS,
                    _CROSS_FLAGS,
                )
            ),
            *(
                Profile((NO_START, *prec, *fast), client)
                for prec, fast, client in product(
                    _PRECISION_SUBSETS,
                    ((), (DAZ,), (FAST,)),
                    ((), ("-mpc64",)),
                )
            ),
        )
    )
)


def minimum_cover(
    *, artifacts_only: bool = False, runtime_only: bool = False
) -> dict[Profile, Profile]:
    groups: dict[tuple[object, ...], Profile] = {}
    result = {}
    for profile in PROFILES:
        if runtime_only:
            key: tuple[object, ...] = profile.expected_state
        else:
            key = profile.artifact_key if artifacts_only else profile.joint_key
        result[profile] = groups.setdefault(key, profile)
    return result
