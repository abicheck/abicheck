/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseCertificate

/-!
# From two ordered traces to an unordered memory snapshot

A snapshot permits address-based comparison because all modeled stores
are separated, even on partial failure. This permits erasing order when
checking the final state. It does not recover order from a snapshot.
-/
namespace AbiLean.PhaseDelta
open PhaseData PhaseFrame
open LiveSpace (Site base)
open DataMemory (Memory Apart)
open DataPlan (Patch Separate Covers applyAll)
open OwnerPlacement (Bases Placed)
open PhaseMachine (Trace Run)
open PhaseSchedule (Visit)
open LiveInstall (Order)

variable {x : Inputs} {b : Bases} {z : Nat} {o : Order} {v : Visit} {t : Trace}
  {ps : List Patch} {p q : Patch}

theorem relocation (valid : Valid x) (placed : Placed b) (o : Order) :
    Separate (o.plan (tape x b)).writes := by
  apply (o.permutation _).symm.pairwise _ (fun {_ _} h => Or.symm h)
  obtain ⟨⟨_,a⟩,⟨_,c⟩,earlier⟩ := valid
  have vd := AliasPlacement.valid a c
  unfold tape
  split
  · exact List.Pairwise.sublist (LivePlan.single_prefix a c b).sublist
      (AliasPlacement.separated placed.1 vd)
  · rename_i t ht
    obtain ⟨_,pre⟩ := earlier t ht
    have distinct := OwnerPlacement.separated (a := OwnerLink.left x.u t)
      (z := OwnerLink.right x.u t) placed vd (pre.1.valid a c)
    exact List.Pairwise.sublist (LivePlan.dual_prefix a c pre b).sublist
      ((LivePlan.interleave_perm _).symm.pairwise distinct (fun {_ _} h => Or.symm h))

theorem apart (ok : Safe x b z) (init : p ∈ updates x b z)
    (fits : LiveLayout.Fits x.u b ps) (slot : q ∈ ps) : Apart p.addr 8 q.addr 8 := by
  obtain ⟨s,ms,hit⟩ := List.mem_flatMap.mp init
  have emb := (ok.valid.tables ms).1
  obtain ⟨_,_,d,seg,_⟩ := (ok.valid.tables ms).1
  have dyn := LiveLayout.guard_iff.mp (ok.data ms seg).1 _ (List.mem_cons_self _ _)
  obtain ⟨low,high⟩ := PhaseTags.within emb seg hit
  obtain ⟨t,y,key,addr⟩ := fits q slot
  obtain ⟨⟨_,a⟩,⟨_,c⟩,_⟩ := ok.valid
  obtain ⟨start,stop⟩ := LiveLayout.bounds (AliasPlacement.valid a c) key
  have far := (LiveSpace.apart_iff ok.placed dyn.1 dyn.2.1 start stop).mpr
    (fun eq => dyn.2.2 y (eq.symm ▸ key))
  dsimp only [Apart] at far ⊢
  omega

theorem separated (ok : Safe x b z) (run : Run o v x b z t) :
    Separate t.stores := by
  rw [(PhaseMachine.run_iff ok).mp run]
  exact List.pairwise_append.mpr ⟨ok.separate,relocation ok.valid ok.placed o,
    fun _ init _ slot => apart ok init (ok.valid.fits b o) slot⟩

theorem point (ok : Safe x b z) (run : Run o v x b z t) (a : Nat) (w : Option UInt8) :
    applyAll (initial x b) t.stores a = w ↔ DataPlan.Byte (initial x b) t.stores a w :=
  DataPlan.byte_iff _ (separated ok run)

theorem snapshot (ok : Safe x b z) (run : Run o v x b z t) (perm : t.stores.Perm ps) :
    applyAll (initial x b) t.stores = applyAll (initial x b) ps :=
  DataPlan.reorder _ (separated ok run) perm

theorem invariant (ok : Safe x b z) (run : Run o v x b z t)
    {t' : Trace} {o' : Order} {v' : Visit} (other : Run o' v' x b z t') :
    applyAll (initial x b) t.stores = applyAll (initial x b) t'.stores := by
  apply snapshot ok run
  rw [(PhaseMachine.run_iff ok).mp run,(PhaseMachine.run_iff ok).mp other]
  exact ((o.permutation _).trans (o'.permutation _).symm).append_left _

end AbiLean.PhaseDelta
