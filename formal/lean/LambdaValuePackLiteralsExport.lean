import AbiLean.LambdaPackConstraints

open AbiLean.LambdaPackConstraints

def main : IO Unit := do
  for client in literalCanonical do
    IO.println client.val
