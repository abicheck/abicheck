import AbiLean.SysvCallAllocation

open AbiLean.SysvCallAllocation

def main : IO Unit := pressures.forM fun s => args.forM fun arg => IO.println (csvRow s arg)
