import AbiLean.ConfigurationBasis

open AbiLean.ConfigurationBasis

def main : IO Unit := do
  IO.println "schedule,dialect,opt,enum,pack,rtti,character"
  for (name, cells) in [("separate", separate), ("joint", joint)] do
    for x in cells do
      let bits := [x.dialect, x.opt, x.shortEnum, x.pack, x.noRtti, x.unsignedChar]
      IO.println (String.intercalate "," (name :: bits.map fun b => if b then "1" else "0"))
