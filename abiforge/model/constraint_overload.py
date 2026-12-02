"""A constrained overload set with one edit in the preferred concept."""

from __future__ import annotations


def header(release: int) -> str:
    preferred = (
        "Base<T> && (sizeof(T) >= 3)",
        "Twin<T> && (sizeof(T) >= 3)",
        "Base<T> && (sizeof(T) >= 5)",
    )[release]
    return f"""template<class T> concept Base = (sizeof(T) >= 2);
template<class T> concept Twin = (sizeof(T) >= 2);
template<class T> concept Preferred = {preferred};
int select(Base auto const&);
long select(Preferred auto const&);
extern "C" int anchor();
"""


def client(size: int, selected_type: str | None = None) -> str:
    call = f"extern char sample[{size}];\nusing Selected = decltype(select(sample));\n"
    if selected_type is None:
        return call
    return (
        call
        + f'static_assert(__is_same(Selected, {selected_type}), "selected overload");\n'
    )
