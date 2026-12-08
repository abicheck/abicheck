"""Bound GCC x86 code-model, positioning and large-data threshold choices."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

from abiforge.model.compiler_multilib import MODES
from abiforge.model.compiler_pic_pie import Codegen, codegen

CODE_MODELS = ("32", "kernel", "large", "medium", "small")
_MODEL_FLAGS = tuple(f"-mcmodel={model}" for model in CODE_MODELS)
_THRESHOLD_FLAGS = ("-mlarge-data-threshold=31", "-mlarge-data-threshold=32")
_POSITIONING = (
    (),
    ("-fpic",),
    ("-fPIC",),
    ("-fpie",),
    ("-fPIE",),
    ("-fno-pic",),
    ("-fPIC", "-fno-pic"),
    ("-fno-pic", "-fPIC"),
)


def _pairs(flags: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in flags), *permutations(flags, 2))


@dataclass(frozen=True)
class Profile:
    machine: str
    models: tuple[str, ...]
    thresholds: tuple[str, ...]
    positioning: tuple[str, ...]

    @property
    def name(self) -> str:
        return "/".join(
            ("+".join(group) or "default")
            for group in (
                (self.machine,),
                self.models,
                self.thresholds,
                self.positioning,
            )
        )

    @property
    def flags(self) -> tuple[str, ...]:
        return (self.machine, *self.models, *self.thresholds, *self.positioning)

    @property
    def model(self) -> str:
        if self.models:
            return self.models[-1].split("=")[1]
        return "32" if self.machine == "-m32" else "small"

    @property
    def threshold(self) -> int:
        return int(self.thresholds[-1].split("=")[1]) if self.thresholds else 65536

    @property
    def codegen(self) -> Codegen:
        return codegen(self.positioning)

    @property
    def large_data(self) -> bool:
        return self.model in {"medium", "large"} and self.threshold < 32

    @property
    def compile_errors(self) -> tuple[str, ...]:
        model = self.model
        errors = []
        if self.models and model in {"32", "kernel"} and self.codegen.pic:
            errors.append(f"cc1: error: code model {model} does not support PIC mode")
        if self.machine == "-m32" and model != "32":
            errors.append(
                f"cc1: error: code model '{model}' not supported in the 32 bit mode"
            )
        elif self.machine != "-m32" and model == "32":
            errors.append(
                "cc1: error: code model '32' not supported in the 64 bit mode"
            )
        elif self.machine == "-mx32" and model in {"medium", "large"}:
            errors.append(f"cc1: error: code model '{model}' not supported in x32 mode")
        return tuple(errors)

    @property
    def text_relocations(self) -> bool:
        return not self.codegen.pic and (
            self.machine != "-m64" or self.model == "large" or self.large_data
        )

    @property
    def link_rejected(self) -> bool:
        return (
            not self.compile_errors
            and not self.codegen.pic
            and not self.text_relocations
        )

    @property
    def text_reference_types(self) -> dict[str, str]:
        if self.machine == "-m32":
            data = (
                "R_386_GOT32X"
                if self.codegen.uses_got
                else "R_386_GOTOFF"
                if self.codegen.pie
                else "R_386_32"
            )
            helper = "R_386_PLT32" if self.codegen.pic else "R_386_PC32"
        elif self.model == "large":
            data = (
                "R_X86_64_GOT64"
                if self.codegen.uses_got
                else "R_X86_64_GOTOFF64"
                if self.codegen.pie
                else "R_X86_64_64"
            )
            helper = "R_X86_64_PLTOFF64" if self.codegen.pic else "R_X86_64_64"
        else:
            if self.codegen.uses_got:
                data = (
                    "R_X86_64_GOTPCRELX"
                    if self.machine == "-mx32"
                    else "R_X86_64_REX_GOTPCRELX"
                )
            elif self.codegen.pie:
                data = "R_X86_64_GOTOFF64" if self.large_data else "R_X86_64_PC32"
            elif self.machine == "-mx32":
                data = "R_X86_64_32"
            else:
                data = "R_X86_64_64" if self.large_data else "R_X86_64_32S"
            helper = "R_X86_64_PLT32"
        return {"model_values": data, "model_empty": data, "model_helper": helper}


PROFILES = tuple(
    Profile(machine, models, thresholds, positioning)
    for machine in MODES
    for models, thresholds, positioning in product(
        _pairs(_MODEL_FLAGS),
        _pairs(_THRESHOLD_FLAGS) if machine == "-m64" else ((),),
        _POSITIONING,
    )
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[object, ...], Profile] = {}
    cover = {}
    for profile in PROFILES:
        code = profile.codegen
        errors = profile.compile_errors
        key: tuple[object, ...]
        if errors:
            key = (
                (errors,)
                if artifacts_only
                else (errors, profile.machine, profile.threshold)
            )
        else:
            key = (
                profile.machine,
                profile.model == "large",
                profile.large_data,
                code.uses_got,
                bool(code.pie),
            )
            if not artifacts_only:
                key += (profile.model, profile.threshold, code)
        cover[profile] = selected.setdefault(key, profile)
    return cover
