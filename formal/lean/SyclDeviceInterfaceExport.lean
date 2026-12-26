import AbiLean.SyclDeviceInterface

open AbiLean.SyclDeviceInterface

def digit (value : Nat) : String := String.singleton (Nat.digitChar value)

/-- `reason,family,bit,name,reach`, then for each old state one hexadecimal digit
per new state, in the order of the rows. `record` rows say what an image holds. -/
def main : IO Unit := do
  for family in families do
    for (bit, name, reach) in family.reasons.enum do
      IO.println s!"reason,{family.name},{bit},{name},{reach.text}"
    let count := family.states.length
    for (old, state) in family.states.enum do
      let answers := (List.range count).map fun new => digit (family.mask old new)
      IO.println s!"state,{family.name},\"{state}\",{"".intercalate answers}"
  for tokens in argumentLists do
    IO.println s!"record,arguments,{argumentText tokens},{argumentRecord tokens}"
  for constant in constants do
    IO.println s!"record,constant,{constantText constant},{constantRecordText constant}"
