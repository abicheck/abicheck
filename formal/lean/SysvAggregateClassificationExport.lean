import AbiLean.SysvAggregateClassification

open AbiLean.SysvAggregateClassification

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => fixtures.forM (fun (name, t) => IO.println (csvRow name t)); return 0
  | ["basis"] => fixtureBasis.forM (fun (name, t) => IO.println (csvRow name t)); return 0
  | ["packed"] => packedFixtures.forM (fun (name, t) => IO.println (csvRow name t)); return 0
  | ["packed-basis"] => packedBasis.forM (fun (name, t) => IO.println (csvRow name t)); return 0
  | ["union"] => unionFixtures.forM (fun (name, t) => IO.println (csvRow name t)); return 0
  | ["union-basis"] => unionBasis.forM (fun (name, t) => IO.println (csvRow name t)); return 0
  | ["union-return"] => unionFixtures.forM (fun (name, t) => IO.println (returnCsvRow name t)); return 0
  | ["union-return-basis"] => unionReturnBasis.forM (fun (name, t) => IO.println (returnCsvRow name t)); return 0
  | ["return"] => returnFixtures.forM (fun (name, t) => IO.println (returnCsvRow name t)); return 0
  | ["return-basis"] => returnBasis.forM (fun (name, t) => IO.println (returnCsvRow name t)); return 0
  | _ => return 1
