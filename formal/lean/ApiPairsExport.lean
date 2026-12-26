import AbiLean.ApiBasis.Pairs.Edits

/-! Prints `formal/fixtures/api_pairs.csv`: for each edit its outcome alone and
with every later edit of the list, one letter each. -/
open AbiLean.ApiBasis.Pairs in
def main : IO Unit := do
  IO.println "edit,alone,with_later"
  let show' (r : Option Release) : Char := (r.map (code ∘ outcome)).getD '.'
  let rec rows : List Edit → List (Task String)
    | [] => []
    | e :: later => Task.spawn (fun _ =>
        s!"{e.name},{show' e.alone},{String.mk (later.map fun o => show' (together e o))}") ::
          rows later
  for row in rows edits do
    IO.println row.get
