/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SysvModeBytes

open AbiLean.SysvModeBytes

def main : IO Unit := do
  for a in states do
    for b in states do
      let masks := [toString (mask a).toNat, toString (mask b).toNat]
      let fields ← match check "entry" (representative a) (representative b) with
      | some (true, some (kind, sym, before, after, text)) =>
        pure [kind, sym, before, after, text]
      | some (false, none) => pure []
      | _ => throw (IO.userError "Invalid mode-byte representative or inconsistent verdict")
      IO.println (String.intercalate "\t" (masks ++ fields))
