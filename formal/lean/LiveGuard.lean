/- SPDX-License-Identifier: Apache-2.0 -/
import OwnerWitness
import AbiLean.LiveRead

/-! The guard checks full dynamic segments, including zero padding.
Only the first selected file matters, even with an arbitrary suffix. -/
namespace AbiLean.LiveGuard
open OwnerWitness (file)
open AliasWitness (host)
open LiveRead (headOK extraOK fileOK)
set_option maxHeartbeats 50000000
set_option maxRecDepth 60000

theorem client : headOK host = true := by decide +kernel

theorem every (x : OwnerWitness.Id) : extraOK (file x) = true := by
  cases x <;> decide +kernel

theorem accepted (x y : OwnerWitness.Id) : LiveRead.guard host (file x) (file y) = true := by
  have ok := every x
  generalize file x = c at ok ⊢
  cases c with
  | none => rfl
  | some f =>
    change fileOK f = true at ok
    simp only [LiveRead.guard,client,ok,every,Bool.and_self]

#print axioms client
#print axioms accepted
end AbiLean.LiveGuard
