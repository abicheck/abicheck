import AbiLean.SwitchOptions

def main : IO Unit :=
  AbiLean.SwitchOptions.csv.forM IO.println
