import AbiLean.SwitchOptions
import AbiLean.SwitchPairs

/-- The table of switches, or with `--pairs` the builds for every two of them. -/
def main (args : List String) : IO Unit :=
  (if args.contains "--pairs" then AbiLean.SwitchPairs.csv else AbiLean.SwitchOptions.csv).forM
    IO.println
