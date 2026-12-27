import AbiLean.ClangRefusals

open AbiLean.ClangRefusals AbiLean.ClangOptions

private def label : History → Nat
  | .baseline => 0
  | .variant => 1
  | .cancel => 2
  | .reenable => 3

def main : IO Unit :=
  AbiLean.ClangRefusals.basis.forM fun (p, a, b) =>
    IO.println s!"{pairs[p.val]!},{label a}{label b},{multiplicity (p,a,b)},{if missingImport (p,a,b) then "missing-import" else "loaded"}"
