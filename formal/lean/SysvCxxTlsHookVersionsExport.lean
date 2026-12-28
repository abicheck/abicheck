import AbiLean.SysvCxxTlsHookVersions

open AbiLean.SysvCxxTlsHookVersions

def main : IO Unit :=
  providers.forM fun p => do
    let required := observe p .required
    let weak := observe p .weak
    let requiredExit := if required.1 then 0 else required.2
    let weakExit := if weak.1 then 0 else weak.2
    IO.println (String.intercalate "," [caseName p, toString requiredExit, toString weakExit,
      if weak.1 then toString weak.2 else "-", toString (observe p .default).2])
