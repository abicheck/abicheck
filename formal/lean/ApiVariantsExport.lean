import AbiLean.ApiVariants.Rows

/-! Reads the schedule in `formal/fixtures/api_variants.csv` and prints it with
the computed outcomes. -/
def main (args : List String) : IO Unit := do
  let path := args.headD "../fixtures/api_variants.csv"
  let lines := ((← IO.FS.readFile path).splitOn "\n").drop 1
  let out ← IO.getStdout
  out.putStrLn
    "class,type,new_type,position,context,spelling,std,old_client,rebuilt,shown,others"
  for line in lines do
    if line ≠ "" then
      match AbiLean.ApiVariants.answer line with
      | some row => out.putStrLn row
      | none => throw (IO.userError s!"not a row: {line}")
