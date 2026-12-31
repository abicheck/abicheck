import AbiLean.SysvCxxEmptyMembers

open AbiLean.SysvCxxEmptyMembers

def main : IO Unit :=
  profiles.forM fun p => do
    let some old := addressesFromPlacement (p.1, false)
      | throw (IO.userError s!"no release address for {caseName p}")
    let some new := addressesFromPlacement p
      | throw (IO.userError s!"no replacement address for {caseName p}")
    IO.println (String.intercalate "," [caseName p, toString (binaryBreak p),
      toString (rejectsReleasedInitializer p), toString (diagnosticClass p).val,
      toString old.1, toString new.1, toString old.2, toString new.2])
