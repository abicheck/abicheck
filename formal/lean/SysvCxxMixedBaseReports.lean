import AbiLean.SysvCxxMixedBases

open AbiLean.SysvCxxMixedBases

def main : IO Unit := do
  for p in profiles do
    for headers in [false, true] do
      let (verdict, findings) := report p headers
      let values := [caseName p, if headers then "L2" else "L1", verdict]
      if findings.isEmpty then IO.println (String.intercalate "\t" values)
      for (kind, symbol, field, before, after, text) in findings do
        IO.println (String.intercalate "\t" (values ++ [kind, symbol, field, before, after, text]))
