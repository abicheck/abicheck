import AbiLean.SyclLaunch

open AbiLean.SyclLaunch

def Case.text (case : Case) : String :=
  let group := case.workGroup.map fun r => "x".intercalate (r.map toString)
  s!"{"+".intercalate case.aspects}/{group.getD ""}/{(case.subGroup.map toString).getD ""}"

/-- For each old state, one digit per new state in the order of the rows: 1 for
an added aspect, 2 for a newly fixed size, 3 for both. -/
def main : IO Unit := do
  for old in cases do
    let row := cases.map fun new =>
      toString ((aspectAdded old new).toNat + 2 * (sizeFixed old new).toNat)
    IO.println s!"{Case.text old},{"".intercalate row}"
