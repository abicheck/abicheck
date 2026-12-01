"""Generate the libraries and unchanged clients for a free-function overload addition."""


def library(edit: str, release: int) -> tuple[str, str]:
    types = {
        "identity": ("long",),
        "add-int": ("long", "int"),
        "add-unsigned": ("long", "unsigned long"),
    }[edit]
    signatures = [f"int f({t})" for t in types]
    header = "\n".join(sig + ";" for sig in signatures)
    # The tens digit identifies the loaded release, the units digit the overload.
    body = "\n".join(
        f"{sig} {{ return {10 * release + i}; }}" for i, sig in enumerate(signatures, 1)
    )
    return header, body


def client(arg: str) -> str:
    literal = {"int": "0", "long": "0L"}[arg]
    return f'extern "C" int printf(const char*, ...); int main() {{ printf("%d", f({literal})); }}'
