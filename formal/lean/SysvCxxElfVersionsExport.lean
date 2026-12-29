import AbiLean.SysvCxxElfVersions

open AbiLean.SysvCxxElfVersions

def main : IO Unit :=
  edits.forM fun e => do
    let values := schedule.map fun q => encode (native e.2 q)
    IO.println (String.intercalate "," (caseName e :: caseName (key e) ::
      toString (versionValue e.1) :: values))
