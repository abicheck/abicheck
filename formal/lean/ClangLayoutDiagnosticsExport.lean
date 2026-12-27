import AbiLean.ClangLayoutOptions

open AbiLean.ClangLayoutOptions

def main : IO Unit := do
  IO.println "profile\tartifact\tunused_order\tpromoted\tinvalid_limit"
  diagnosticBasis.forM fun key => do
    let (artifact, order, promoted, invalid) := key
    let artifactText := match artifact with
      | none => "refused"
      | some (cxx, opt, cap, e, w) =>
        s!"{cxx.toNat},{opt.toNat},{cap},{e.toNat},{w.toNat}"
    let orderText := #["-", "1", "0", "10", "01"][order.val]'order.isLt
    let invalidText := invalid.elim "-" fun word => if word then "invalid" else "-1"
    IO.println (String.intercalate "\t" [
      String.intercalate "+" (diagnosticFlags key),
      artifactText, orderText, toString promoted.toNat, invalidText])
