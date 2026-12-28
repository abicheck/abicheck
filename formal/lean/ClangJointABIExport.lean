import AbiLean.ClangJointABI

open AbiLean.ClangJointABI

private def triples := #["x86_64-linux-gnu", "aarch64-linux-gnu", "i386-linux-gnu"]

def main : IO Unit :=
  keys.forM fun k => do
    let (target, pack, enumWidth, wcharWidth) := k
    IO.println s!"{triples[target.val]!},{pack.toNat}{enumWidth.toNat}{wcharWidth.toNat},{multiplicity k}"
