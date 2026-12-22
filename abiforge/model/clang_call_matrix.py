# SPDX-License-Identifier: Apache-2.0
"""Finite Linux release-call schedules and public client translation units."""

from __future__ import annotations

from dataclasses import dataclass

from abiforge.model.clang_frontier import AMD64, I386

ARM = "--target=aarch64-linux-gnu"


@dataclass(frozen=True)
class Family:
    name: str
    target: str
    header: str
    body: str
    client: str
    symbols: tuple[str, ...]
    controls: tuple[str, ...]
    size: int
    representatives: tuple[int, ...]

    def indices(self, full: bool) -> tuple[int, ...]:
        return tuple(range(self.size)) if full else self.representatives

    def representative(self, index: int) -> int:
        return self.representatives[index % len(self.representatives)]

    def flags(self, index: int) -> list[str]:
        if self.target == I386:
            reg = index % 4
            cleanup = "-mrtd" if index % 8 >= 4 else "-mno-rtd"
            prior = (
                [
                    "-mregparm=" + str(3 - reg),
                    "-mno-rtd" if cleanup == "-mrtd" else "-mrtd",
                ]
                if index >= 8
                else []
            )
            return [I386, *prior, f"-mregparm={reg}", cleanup]
        if self.name == "destructor":
            return [ARM]
        return [
            self.target,
            "-fclang-abi-compat=" + ("4.0", "5", "3.8", "latest")[index],
        ]

    def public_header(self, index: int) -> str:
        return self.header.replace("ATTR", "[[clang::trivial_abi]]" if index else "")


REGISTERS = Family(
    "registers",
    I386,
    """void store(int *);
int load(int,int *);
void *advance(int,void *,int);
int sum(int,int,int,int);
int __attribute__((cdecl,regparm(0))) fixed(int);
int variadic(int,...);""",
    """void store(int *p){*p=1;}
int load(int x,int *p){return x+*p;}
void *advance(int a,void *p,int b){return (char *)p+a+b;}
int sum(int a,int b,int c,int d){return a+b+c+d;}
int fixed(int n){return n;}
int variadic(int n,...){return n;}""",
    """int client(int *p){
    store(p);
    return load(1,p)+sum(1,2,3,4)+fixed(1)+variadic(0,1)+(advance(0,p,0)==p);
}""",
    ("store", "load", "advance", "sum"),
    ("fixed", "variadic"),
    16,
    tuple(range(8)),
)


def deleted(target: str) -> Family:
    return Family(
        "deleted-arm" if target == ARM else "deleted-amd",
        target,
        """struct Handle {Handle(const Handle&)=delete; int n;};
struct Wide {Wide(const Wide&)=delete; long x,y;};
struct Two {Two(const Two&)=delete; int x,y;};
int second(int,Handle);
int pair(Handle,Handle);
int tail(void*,Handle,int);
int wide(Wide);
int duo(Two);
int inspect(const Handle&);""",
        """int second(int a,Handle b){return a+b.n;}
int pair(Handle a,Handle b){return a.n+b.n;}
int tail(void*,Handle h,int x){return h.n+x;}
int wide(Wide w){return w.x+w.y;}
int duo(Two w){return w.x+w.y;}
int inspect(const Handle& h){return h.n;}""",
        """int client(int n){
    return second(n,Handle{n})+pair(Handle{n},Handle{n})+tail(nullptr,Handle{n},n)
          +wide(Wide{n,n})+duo(Two{n,n})+inspect(Handle{n});
}""",
        (
            "_Z6secondi6Handle",
            "_Z4pair6HandleS_",
            "_Z4tailPv6Handlei",
            "_Z4wide4Wide",
            "_Z3duo3Two",
        ),
        ("_Z7inspectRK6Handle",),
        4,
        (0, 1),
    )


DESTRUCTOR = Family(
    "destructor",
    ARM,
    """struct ATTR Box {int n; ~Box(){}};
int accept(Box);
int multi(int,Box,int);
Box result(int);
Box both(Box);
int observe(const Box&);""",
    """int accept(Box b){return b.n;}
int multi(int a,Box b,int c){return a+b.n+c;}
Box result(int n){return {n};}
Box both(Box b){return b;}
int observe(const Box& b){return b.n;}""",
    """int client(int n){
    return accept(Box{n})+multi(n,Box{n},n)+result(n).n+both(Box{n}).n+observe(Box{n});
}""",
    ("_Z6accept3Box", "_Z5multii3Boxi", "_Z6resulti", "_Z4both3Box"),
    ("_Z7observeRK3Box",),
    2,
    (0, 1),
)

FAMILIES = (REGISTERS, deleted(AMD64), deleted(ARM), DESTRUCTOR)
