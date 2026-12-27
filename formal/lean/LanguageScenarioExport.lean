import AbiLean.LanguageScenarios

def main (args : List String) : IO Unit := do
  let rows ← match args with
    | [] => pure AbiLean.LanguageScenarios.rows
    | ["reduced"] => pure AbiLean.LanguageScenarios.reducedRows
    | _ => throw (IO.userError "usage: LanguageScenarioExport [reduced]")
  rows.forM IO.println
