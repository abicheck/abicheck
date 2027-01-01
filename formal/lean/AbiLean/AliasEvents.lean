/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageModel

/-! A failure in the second call preserves the first returned word.
Fault coordinates are relative to the reader entry and to the owner. -/
namespace AbiLean.AliasModel
open PageRead (Denial)

inductive Event where
  | dependency
  | version
  | missingPeer
  | missingSlot
  | first (pc addr index : Nat) (reason : Denial)
  | second (x pc addr index : Nat) (reason : Denial)
  | returned (x y status : Nat)
  deriving Repr, DecidableEq

def Rejected : Event → Prop
  | .dependency | .version | .missingPeer | .missingSlot => True
  | _ => False

def success (x y : Nat) := Event.returned x y (NeededMachine.result x y % 256)
end AbiLean.AliasModel
