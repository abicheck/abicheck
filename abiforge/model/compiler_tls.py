"""Bound GCC x86-64 TLS models, descriptor dialects and segment references."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

MODELS = ("global-dynamic", "local-dynamic", "initial-exec", "local-exec")
DIALECTS = ("gnu", "gnu2")
SEGMENT_REFS = ("-mtls-direct-seg-refs", "-mno-tls-direct-seg-refs")


def _orders(options: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((value,) for value in options), *permutations(options, 2))


@dataclass(frozen=True)
class Profile:
    models: tuple[str, ...]
    dialects: tuple[str, ...]
    segment_refs: tuple[str, ...]

    @property
    def name(self) -> str:
        return "--".join(
            "+".join(order) or "default"
            for order in (self.models, self.dialects, self.segment_refs)
        )

    @property
    def flags(self) -> tuple[str, ...]:
        return (
            *(f"-ftls-model={model}" for model in self.models),
            *(f"-mtls-dialect={dialect}" for dialect in self.dialects),
            *self.segment_refs,
        )

    @property
    def model(self) -> str:
        return self.models[-1] if self.models else "global-dynamic"

    @property
    def dialect(self) -> str:
        return self.dialects[-1] if self.dialects else "gnu"

    @property
    def direct(self) -> bool:
        return self.segment_refs[-1:] != ("-mno-tls-direct-seg-refs",)

    @property
    def builds_shared_library(self) -> bool:
        return self.model != "local-exec"

    @property
    def loads_large_tls_late(self) -> bool:
        return self.model in ("global-dynamic", "local-dynamic")

    def relocation_types(self, *, late: bool) -> tuple[str, ...]:
        if self.model == "initial-exec":
            return ("GOTTPOFF",)
        if self.model == "local-exec":
            return ("TPOFF32",)
        if self.dialect == "gnu2":
            desc = ("GOTPC32_TLSDESC", "TLSDESC_CALL")
            return (
                ("DTPOFF32", *desc)
                if self.model == "local-dynamic" and not late
                else desc
            )
        if self.model == "local-dynamic":
            return ("DTPOFF32", "TLSLD")
        return ("TLSGD",) if late else ("DTPOFF32", "TLSGD", "TLSLD")

    @property
    def linked_relocation_types(self) -> tuple[str, ...]:
        if self.model == "initial-exec":
            return ("TPOFF64",)
        if self.dialect == "gnu2":
            return ("TLSDESC",)
        if self.model == "local-dynamic":
            return ("DTPMOD64",)
        return ("DTPMOD64", "DTPOFF64")

    @property
    def late_segment_access(self) -> str:
        if self.dialect == "gnu" and self.loads_large_tls_late:
            return "resolver"
        return "indexed" if self.direct else "thread-pointer"


PROFILES = tuple(
    Profile(*args)
    for args in product(_orders(MODELS), _orders(DIALECTS), _orders(SEGMENT_REFS))
)


def minimum_cover() -> dict[Profile, Profile]:
    selected: dict[tuple[str, str | None, bool | None], Profile] = {}
    return {
        profile: selected.setdefault(
            (
                profile.model,
                profile.dialect if profile.model.endswith("-dynamic") else None,
                None
                if profile.model.endswith("-dynamic") and profile.dialect == "gnu"
                else profile.direct,
            ),
            profile,
        )
        for profile in PROFILES
    }
