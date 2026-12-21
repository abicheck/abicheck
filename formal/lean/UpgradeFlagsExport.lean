import AbiLean.UpgradeFlags

open AbiLean.UpgradeFlags

def buildId (p : Profile) : String :=
  s!"O{if p.optimized then 2 else 0}-p{p.cap}-e{p.shortEnum.toNat}-w{p.shortWide.toNat}"

def main : IO Unit := do
  IO.println "id,representative,size,align,mode_size,wchar_size,mode_at,code_at,tail_at"
  for p in full do
    let k := layout p
    IO.println s!"{buildId p},{buildId (representative p)},{k.size},{k.alignment},{k.modeWidth},{k.wideWidth},{k.modeOffset},{k.codeOffset},{k.tailOffset}"
