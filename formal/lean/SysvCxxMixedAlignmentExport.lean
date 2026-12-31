import AbiLean.SysvCxxMixedAlignment

open AbiLean.SysvCxxMixedAlignment

def emit (data : Nat) (inner : Alignment) (steps : List SizedStep) (rows : List Placement) : IO Unit :=
  let schedule := String.intercalate "+" (steps.map fun (s, extra) =>
    s!"{s.mode.label}:{bytes s.field}:{extra + 1}")
  let placements := String.intercalate "+" (rows.map fun p => s!"{p.offset}:{p.size}:{bytes p.alignment}")
  IO.println s!"{data},{bytes inner},{schedule},{placements}"

def main : IO UInt32 := do
  for ((inner, step, data), row) in table do
    emit data inner [(step, 0)] [row]
  for (data, inner, steps) in sizedFixtures do
    match tableSizedChain data inner steps with
    | some rows => emit data inner steps rows
    | none => return 1
  for (data, inner, steps) in longChains do
    match tableChain data inner steps with
    | some rows => emit data inner (steps.map (·, 0)) rows
    | none => return 1
  return 0
