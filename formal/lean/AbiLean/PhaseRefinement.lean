/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseCertificate

/-!
# Erasing initialization and cache choices preserves the relocation trace

The reference machine fetches all its metadata at every step. The phased
machine adjusts selected dynamic words, normalizes the cache and only
revisits requested objects. On their common domain they agree on each
relocation in order, including the prefix on refusal and the final report.
-/
namespace AbiLean.PhaseRefinement
open PhaseCertificate PhaseCheck
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerModel (Report)
open PageModel (Mode)
open RelayFiles (File)
open LiveInstall (Order)

def erase (t : Trace) : LiveTrace.Trace := t.map PhaseMachine.Trace.reloc

variable {o : Order} {v : Policy} {h : Host} {s : Search} {pre : Option File}
  {m : Mode} {b : Bases} {z : Nat} {t : Trace} {r : Report} {old : LiveTrace.Trace}

theorem project (placed : Placed b) (run : Observed o v h s pre m b z t r) :
    LiveTrace.Observed o h s pre m b (erase t) r := by
  obtain ⟨input,selected,exec⟩ := run
  cases input with
  | none =>
    cases selected with
    | absent base miss valid =>
      cases t with
      | some _ => exact False.elim exec
      | none =>
        rw [Local] at exec
        subst r
        exact ⟨_,_,base,miss,rfl,.absent rfl valid (AliasLink.dependency_failure base)⟩
  | some x =>
    have ok := selected.safe placed
    cases t with
    | none => exact False.elim exec
    | some t =>
      rw [Local] at exec
      obtain ⟨steps,finish⟩ := exec
      cases selected with
      | single base pick plain file _ =>
        have g := PhaseStop.single_guard base file ok
        have reference := PhaseStop.single_steps base file ok steps
        have ans := (PhaseStop.single base file ok steps).mp finish
        obtain ⟨ps,status,other,stop⟩ :=
          (LiveExecution.single_iff (o := o) base file g placed).mpr ans
        obtain ⟨rfl,rfl⟩ := LiveLoop.Run.unique other reference
        subst pre
        exact ⟨_,_,base,pick,g,.single rfl rfl file reference stop⟩
      | dual base pick loaded file extra _ =>
        have g := PhaseStop.dual_guard base file extra ok
        have reference := PhaseStop.dual_steps base file extra ok steps
        have ans := (PhaseStop.dual base file extra ok steps).mp finish
        obtain ⟨ps,status,other,stop⟩ :=
          (LiveExecution.dual_iff (o := o) base file extra g placed).mpr ans
        obtain ⟨rfl,rfl⟩ := LiveLoop.Run.unique other reference
        subst pre
        exact ⟨_,_,base,pick,g,.dual rfl rfl file extra reference stop⟩

theorem erase_iff (placed : Placed b) (dom : PhaseScope.Domain h s pre b z) (v : Policy) :
    LiveTrace.Observed o h s pre m b old r ↔
      ∃ t, Observed o v h s pre m b z t r ∧ erase t = old := by
  constructor
  · intro original
    obtain ⟨t,w,run,_⟩ := (coverage placed o v m).mp dom
    have pair := Prod.mk.inj (Option.some.inj
      ((LiveTrace.computes placed (project placed run)).symm.trans
        (LiveTrace.computes placed original)))
    exact ⟨t,pair.2 ▸ run,pair.1⟩
  · rintro ⟨_,run,rfl⟩
    exact project placed run

theorem inspect_iff (placed : Placed b) (dom : PhaseScope.Domain h s pre b z) (v : Policy) :
    LiveTrace.inspect o h s pre m b = some (old,r) ↔
      ∃ t, inspect o v h s pre b z m = some (t,r) ∧ erase t = old := by
  simp only [LiveTrace.projection placed,erase_iff placed dom v,projection placed]

end AbiLean.PhaseRefinement
