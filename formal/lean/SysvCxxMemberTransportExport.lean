import AbiLean.SysvCxxMemberTransport

open AbiLean.SysvCxxMemberTransport

def main : IO Unit :=
  edits.forM fun e => do
    let observations := [Probe.marker, .field, .pressure, .methodWord].map (fun q => toString (value q e))
    IO.println (String.intercalate "," (caseName e :: caseName (canonical e) ::
      toString (parameterChanged e) :: toString (storageChanged e) :: observations))
