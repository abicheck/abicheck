import AbiLean.ApiBasis

/-! Prints `formal/fixtures/api_witnesses.csv`. -/
def main : IO Unit := do
  IO.println "witness,old_client,rebuilt"
  for w in AbiLean.ApiBasis.Witnesses.all do
    IO.println w.csv
