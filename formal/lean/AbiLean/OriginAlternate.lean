/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OriginMapping

/-! A different claim about exactly one key's backing bytes preserves
every label and seal mask. This is a change to the supplied inventory,
never a write to a sealed object in a running machine. -/
namespace AbiLean.OriginAlternate
open OriginReceipt
open GnuImage (Raw)

def revise (key : Nat) (raw : Raw) (obj : Sample) : Sample :=
  { obj with bytes := if obj.key = key then raw else obj.bytes }

def claim (cap : Capture) (raw : Raw) : Capture :=
  { cap with samples := cap.samples.map (revise (cap.keys .owner) raw) }

theorem metadata (cap : Capture) (raw : Raw) :
    (claim cap raw).raw = cap.raw ∧ (claim cap raw).pipe = cap.pipe ∧
    (claim cap raw).keys = cap.keys ∧
    (claim cap raw).samples.map (fun o => (o.key,o.mask)) =
      cap.samples.map (fun o => (o.key,o.mask)) := by
  refine ⟨rfl,rfl,rfl,?_⟩
  rw [claim,List.map_map]
  rfl

theorem distinct {cap : Capture} {raw : Raw} {s : OwnerPath.Search}
    {pre : Option RelayFiles.File} (ok : Distinct s pre cap) :
    Distinct s pre (claim cap raw) := by
  refine ⟨?_,ok.2⟩
  simp only [claim,List.map_map]
  exact ok.1

theorem changed {xs : List Sample} {old : Raw} {k : Nat}
    (read : inventory xs k = some old) (key : Nat) (raw : Raw) :
    inventory (xs.map (revise key raw)) k = some (if k = key then raw else old) := by
  induction xs with
  | nil => simp [inventory] at read
  | cons x xs ih =>
    by_cases eq : x.key = k
    · simp [inventory,List.find?,eq,Option.ite_none_right_eq_some] at read
      simp [inventory,List.find?,revise,eq,read.1,read.2]
    · have no : (x.key == k) = false := by simp [eq]
      have prev : inventory xs k = some old := by
        simpa [inventory,List.find?,no] using read
      simpa [inventory,List.find?,no,revise] using ih prev

end AbiLean.OriginAlternate
