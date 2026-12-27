import AbiLean.ClangLayoutOptions

def main : IO Unit :=
  AbiLean.ClangLayoutOptions.basis.forM fun
    | none => IO.println "refused"
    | some (cxx, optimized, cap, e, w) =>
      IO.println s!"{cxx.toNat},{optimized.toNat},{cap},{e.toNat},{w.toNat}"
