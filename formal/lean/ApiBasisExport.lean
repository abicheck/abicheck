import AbiLean.ApiBasis

/-! Prints `formal/fixtures/api_basis.csv`. -/
def main : IO Unit := do
  IO.println "class,edit,old_client,rebuilt"
  for row in AbiLean.ApiBasis.rows do
    IO.println row.csv
