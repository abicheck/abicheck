"""Bound GCC x86-64 outgoing arguments, frame pointers and call helpers."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

ACCUMULATE = ("-maccumulate-outgoing-args", "-mno-accumulate-outgoing-args")
PUSH = ("-mpush-args", "-mno-push-args")
XLOGUES = ("-mcall-ms2sysv-xlogues", "-mno-call-ms2sysv-xlogues")
PROBE = ("-mstack-arg-probe", "-mno-stack-arg-probe")
FRAME = ("-fomit-frame-pointer", "-fno-omit-frame-pointer")
LEAF = ("-momit-leaf-frame-pointer", "-mno-omit-leaf-frame-pointer")
_FAMILIES = (ACCUMULATE, PUSH, XLOGUES, PROBE, FRAME, LEAF)


@dataclass(frozen=True)
class Profile:
    accumulate: tuple[str, ...] = ()
    push: tuple[str, ...] = ()
    xlogues: tuple[str, ...] = ()
    probe: tuple[str, ...] = ()
    frame: tuple[str, ...] = ()
    leaf: tuple[str, ...] = ()

    @property
    def groups(self) -> tuple[tuple[str, ...], ...]:
        return (
            self.accumulate,
            self.push,
            self.xlogues,
            self.probe,
            self.frame,
            self.leaf,
        )

    @property
    def flags(self) -> tuple[str, ...]:
        return tuple(flag for group in self.groups for flag in group)

    @property
    def name(self) -> str:
        return "/".join("+".join(group) or "default" for group in self.groups)

    @property
    def probes_stack(self) -> bool:
        return self.probe[-1:] == (PROBE[0],)

    @property
    def accumulates_arguments(self) -> bool:
        return self.probes_stack or self.accumulate[-1:] == (ACCUMULATE[0],)

    @property
    def pushes_arguments(self) -> bool:
        return self.push[-1:] != (PUSH[1],)

    @property
    def uses_xlogues(self) -> bool:
        return self.xlogues[-1:] == (XLOGUES[0],)

    @property
    def omits_general_frame(self) -> bool:
        return self.frame[-1:] != (FRAME[1],)

    @property
    def omits_leaf_frame_only(self) -> bool:
        return not self.omits_general_frame and self.leaf[-1:] == (LEAF[0],)

    @property
    def probe_warning(self) -> bool:
        return self.probes_stack and self.accumulate[-1:] == (ACCUMULATE[1],)

    @property
    def compiler_settings(self) -> dict[str, bool]:
        return {
            ACCUMULATE[0]: self.accumulates_arguments,
            PUSH[0]: self.pushes_arguments,
            PUSH[1]: not self.pushes_arguments,
            XLOGUES[0]: self.uses_xlogues,
            PROBE[0]: self.probes_stack,
            FRAME[0]: self.omits_general_frame or self.omits_leaf_frame_only,
            LEAF[0]: self.omits_leaf_frame_only,
        }

    @property
    def artifact_key(self) -> tuple[bool, ...]:
        # In this fixture, retaining both kinds of frame pointer makes
        # preallocated argument slots and disabled pushes equivalent.
        distinguish_accumulation = (
            self.probes_stack or self.omits_general_frame or self.omits_leaf_frame_only
        )
        return (
            self.pushes_arguments and not self.accumulates_arguments,
            self.accumulates_arguments and distinguish_accumulation,
            self.uses_xlogues,
            self.probes_stack,
            self.omits_general_frame,
            self.omits_leaf_frame_only,
        )


_SINGLES = tuple(((), (yes,), (no,)) for yes, no in _FAMILIES)
_EXPLICIT = tuple(((yes,), (no,)) for yes, no in _FAMILIES)
PROFILES = (
    *(Profile(*groups) for groups in product(*_SINGLES)),
    *(
        Profile(*groups)
        for index, pair in enumerate(_FAMILIES)
        for groups in product(
            *_EXPLICIT[:index], (pair, pair[::-1]), *_EXPLICIT[index + 1 :]
        )
    ),
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[object, ...], Profile] = {}
    result = {}
    for profile in PROFILES:
        key: tuple[object, ...] = profile.artifact_key
        if not artifacts_only:
            key += (tuple(profile.compiler_settings.items()), profile.probe_warning)
        result[profile] = selected.setdefault(key, profile)
    return result
