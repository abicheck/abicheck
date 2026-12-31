"""ADR-093 WS-1 form codes for the domain and Linux batches (split from seed_observable_at.py).

The catalog value for each form is rebuilt from these entries; the rationale text
is verbatim from the matching taxonomy module (build.py, platform_1.py).
"""

from __future__ import annotations

WS1_FORMS: dict[str, tuple[tuple[tuple[str, ...], ...], str, tuple[str, ...], str]] = {
    # WS-1 domain families (ADR-093, build/numpy/wheel/bundle): the package-scope
    # rationale and the DWARF-only sibling-signature rationale, verbatim from
    # abicheck/model/change_catalog/build.py.
    "B:SCOPE": (
        (("B",),),
        "requires package/set scope: the wheel archive, bundle artifact set or instantiation manifest is the comparison scope, orthogonal to per-artifact evidence; the fact itself is read from the binary (B)",
        (),
        "_OBS_B_SCOPE",
    ),
    "B:ELF:SCOPE": (
        (("B",),),
        "requires package/set scope: the wheel archive, bundle artifact set or instantiation manifest is the comparison scope, orthogonal to per-artifact evidence; the fact itself is read from the binary (B)",
        ("elf",),
        "_OBS_B_ELF_SCOPE",
    ),
    # WS-1 Linux batch (ADR-093): the namesake dynamic-table rationale, verbatim from
    # abicheck/model/change_catalog/platform_1.py.
    "BH:COOKIE": (
        (("B", "H"),),
        "the header states the class's trivial destructor, and an inline operator delete[] exports no symbol",
        (),
        "_OBS_H_COOKIE",
    ),
    "BH:TLS": (
        (("B", "H"),),
        "the header spells constinit; the export table carries the initializer",
        ("elf",),
        "_OBS_BH_TLS",
    ),
    "BH:ELF": (
        (("B", "H"),),
        "declared in the public header on both sides; the bare-name export is visible only in the dynamic table (B), so binary-only or DWARF-only runs see a weaker finding",
        ("elf",),
        "_OBS_BH_ELF",
    ),
    "BD:DWARF": (
        (("B", "D"),),
        "the signature or layout of a sibling's type is read from DWARF; the stripped binary alone reports the weaker unverified or no finding",
        (),
        "_OBS_BD_DWARF",
    ),
    "B:ELF_X86_64": ((("B",),), "", ("elf",), "_OBS_B_ELF_X86_64"),
    "DH:ELF_X86_64": (
        (("B", "D"), ("B", "H")),
        "layout or type fact: DWARF and the public header both carry it",
        ("elf",),
        "_OBS_DH_ELF_X86_64",
    ),
    "DH:ELF_AARCH64": (
        (("B", "D"), ("B", "H")),
        "DWARF or headers carry virtual-base order where the ELF word reader is unavailable",
        ("elf",),
        "_OBS_DH_ELF_AARCH64",
    ),
    # plain char and long double: x86-64 SysV public C header slots fix the representation
    "DBDH:ELF_X86_64": (
        (("B", "D"), ("B", "BD"), ("B", "H")),
        "Public C header slots, DWARF or build data establish the scalar representation.",
        ("elf",),
        "_OBS_DBDH_AMD64",
    ),
    "DBD:ELF_AARCH64": (
        (("B", "D"), ("B", "BD")),
        "compiler-flag fact: the header never carries it; DWARF and build data do",
        ("elf",),
        "_OBS_DBDH_AMD64",
    ),
    "DBD:PE_MACHO": (
        (("B", "D"), ("B", "BD")),
        "compiler-flag fact: the header never carries it; DWARF and build data do",
        ("pe", "macho"),
        "_OBS_DBDH_AMD64",
    ),
}
