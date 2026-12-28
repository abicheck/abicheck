import AbiLean.SysvBitFieldTransport

open AbiLean.SysvBitFieldTransport

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => fixtures.forM (fun (name, fields) => IO.println (csvRow name fields)); return 0
  | ["basis"] => basis.forM (fun (name, fields) => IO.println (csvRow name fields)); return 0
  | ["result-basis"] => resultBasis.forM (fun (name, fields) => IO.println (csvRow name fields)); return 0
  | _ => return 1
