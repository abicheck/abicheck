import AbiLean.ClangRecovery

open AbiLean.ClangRecovery AbiLean.ClangOptions

def main : IO Unit :=
  basis.forM fun (p, a, b) =>
    IO.println s!"{pairs[p.val]!},{(effective a).toNat}{(effective b).toNat},{if isPartial (p,a,b) then "partial" else "unobserved"},{multiplicity (p,a,b)}"
