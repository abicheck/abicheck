import AbiLean.CallSiteUpgrade
open AbiLean.CallSiteUpgrade

def main : IO Unit := do
  for r in List.range 4 do
    let name := #["base_default","derived_default","base_explicit","derived_explicit"][r]!
    IO.println s!"virtual,{name},{argument r false},{argument r true},{(virtualSelection.testBit r).toNat}"
  for braces in [true,false] do
    let name := if braces then "braces" else "parens"
    IO.println s!"constructor,{name},{ctor braces false},{ctor braces true},{(ctorSelection.testBit braces.toNat).toNat}"
  for r in List.range 4 do
    let name := #["unqualified_item","qualified_item","unqualified_base","qualified_base"][r]!
    IO.println s!"adl,{name},{adlTarget r false},{adlTarget r true},{(adlSelection.testBit r).toNat}"
