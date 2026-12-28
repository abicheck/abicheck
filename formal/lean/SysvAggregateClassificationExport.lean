import AbiLean.SysvAggregateClassification

open AbiLean.SysvAggregateClassification

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => fixtures.forM (fun (name, t) => IO.println (csvRow name t)); return 0
  | ["basis"] => fixtureBasis.forM (fun (name, t) => IO.println (csvRow name t)); return 0
  | ["packed"] => packedFixtures.forM (fun (name, t) => IO.println (csvRow name t)); return 0
  | ["packed-basis"] => packedBasis.forM (fun (name, t) => IO.println (csvRow name t)); return 0
  | _ => return 1
