/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OriginLast
import AbiLean.OriginMapping

/-! Independent reconstructions may disagree about normalized text or
directory order. The last annotated close and one trusted sample suffice
to identify the selected provider for a fixed host and preload. -/
namespace AbiLean.OriginUnique
open OriginReceipt
open OwnerPlacement (Bases)
open OwnerPath (Search select)
open AliasFiles (Host)
open RelayFiles (File)
open DiscoverFormat (Context need)
open DiscoverTranscript (Evidence)
open OwnerModel (Report)

variable {c c' : Context} {h h' : Host} {s s' : Search} {pre pre' : Option File}
  {b b' : Bases} {z z' : Nat} {e e' : Evidence} {cap cap' : Capture} {r w : Report}

theorem key (left : verify c h s pre b z e cap = some r)
    (right : verify c' h' s' pre' b' z' e' cap' = some w)
    (same : cap.raw = cap'.raw) : cap.keys .owner = cap'.keys .owner := by
  have a := (verify_iff PhaseCheck.ordinary).mp left
  have d := (verify_iff PhaseCheck.ordinary).mp right
  obtain ⟨_,trace,_⟩ := a.tape
  obtain ⟨_,trace',_⟩ := d.tape
  obtain ⟨_,_,⟨_,hit⟩,_,_,lines⟩ := a
  obtain ⟨_,_,⟨_,hit'⟩,_,_,lines'⟩ := d
  rw [same] at lines
  exact OriginLast.unique hit trace lines hit' trace' lines'

theorem unique (left : verify c h s pre b z e cap = some r)
    (right : verify c' h s' pre b' z' e' cap' = some w)
    (same : cap.raw = cap'.raw)
    (measured : inventory cap.samples (cap.keys .owner) =
      inventory cap'.samples (cap.keys .owner)) :
    select s need = select s' need ∧ r = w := by
  obtain ⟨raw,a,f,first⟩ := OriginMapping.bound_owner ((verify_iff PhaseCheck.ordinary).mp left)
  obtain ⟨other,d,g,second⟩ := OriginMapping.bound_owner ((verify_iff PhaseCheck.ordinary).mp right)
  rw [key left right same] at a measured
  have eq := Option.some.inj (a.symm.trans (measured.trans d))
  cases eq
  exact ⟨f.trans g.symm,Option.some.inj (first.symm.trans second)⟩

end AbiLean.OriginUnique
