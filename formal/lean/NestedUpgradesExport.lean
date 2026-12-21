import AbiLean.NestedUpgrades

open AbiLean.NestedUpgrades

def nameOfProfile (p : Profile) : String :=
  s!"O{if p.opt then 2 else 0}-p{p.cap}-e{p.short.toNat}"

def main : IO Unit := do
  IO.println "id,as_old,as_new,width,alignment,stride,second_mode,marker,size"
  for p in full do
    let l := layout p
    let old := nameOfProfile (rep true p)
    let new := nameOfProfile (rep false p)
    IO.println s!"{nameOfProfile p},{old},{new},{l.width},{l.align},{l.stride},{l.secondMode},{l.marker},{l.size}"
