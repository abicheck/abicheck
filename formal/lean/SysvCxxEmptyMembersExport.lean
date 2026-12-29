import AbiLean.SysvCxxEmptyMembers

open AbiLean.SysvCxxEmptyMembers

def main : IO Unit :=
  profiles.forM fun p => do
    let old := releasedAddresses p
    let new := addresses p
    IO.println (String.intercalate "," [caseName p, toString (binaryBreak p),
      toString (rejectsReleasedInitializer p), toString (diagnosticClass p).val,
      toString old.1, toString new.1, toString old.2, toString new.2])
