/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseProof

/-!
# Exactly how much order information survives a snapshot

For a ready run the order in this contract is a parameter. Even with
every captured byte, the original ELF files, fixed placement, the
debugger pointer and the full client report, every permutation of the
relocation stores has the same evidence. This is about identification
from the observations, not the schedules implemented by a given glibc.
-/
namespace AbiLean.PhaseLimits
open PhaseData PhaseProof
open PhaseFiles (Selected)
open PhaseCheck (Policy)
open PhaseMachine (Trace Run)
open OwnerPlacement (Bases)
open OwnerModel (Report)
open OwnerPath (Search)
open PageModel (Mode)
open AliasFiles (Host)
open RelayFiles (File)
open DsoLoad (Bytes)
open LiveInstall (Order)
open DataPlan (Patch Separate)

variable {o : Order} {v : Policy} {h : Host} {s : Search} {pre : Option File}
  {b : Bases} {z : Nat} {m : Mode} {raw : Bytes} {t u : Trace} {r : Report}

private theorem stop (o : Order) (x : Inputs) (b : Bases) :
    (o.plan (tape x b)).stop = (tape x b).stop := by
  unfold LiveInstall.Order.plan
  split <;> rfl

theorem replay (e : Evidence o v h s pre b z m raw t r) (i : Order) (j : Policy) :
    ∃ u, Evidence i j h s pre b z m raw u r ∧ u.setup = t.setup ∧
      u.reloc.stop = t.reloc.stop ∧ u.reloc.writes.Perm t.reloc.writes := by
  obtain ⟨placed,x,rows,sel,run,done,finish,fmt,cover,bytes⟩ := e
  have ok := sel.safe placed
  let u := PhaseMachine.result i x b z
  have alt : Run i (j x) x b z u := (PhaseMachine.run_iff ok).mpr rfl
  have other : u.reloc.stop = t.reloc.stop := by
    rw [(PhaseMachine.run_iff ok).mp run]
    exact (stop i x b).trans (stop o x b).symm
  have answer := ((PhaseCertificate.local_iff (o := o) (v := v) (m := m)
    (t := some t) (r := r) placed sel).mp ⟨run,finish⟩).2
  have observed := (PhaseCertificate.local_iff (o := i) (v := j) (m := m)
    (t := some u) (r := r) placed sel).mpr
    ⟨by rw [PhaseCheck.trace,PhaseMachine.drive_eq ok,Option.map_some],answer⟩
  rw [PhaseCertificate.Local] at observed
  have same := PhaseDelta.invariant ok run alt
  unfold PhaseCapture.Matches at bytes
  rw [same] at bytes
  refine ⟨u,⟨placed,x,rows,sel,alt,by rw [other]; exact done,observed.2,fmt,cover,bytes⟩,
    ?_,other,?_⟩
  · rw [(PhaseMachine.run_iff ok).mp run]; rfl
  · rw [(PhaseMachine.run_iff ok).mp run]
    exact (i.permutation _).trans (o.permutation _).symm

/-- Necessary and sufficient condition on a proposed relocation list.
The cache schedule can be prescribed independently. -/
theorem orders_iff (e : Evidence o v h s pre b z m raw t r)
    (j : Policy) (ps : List Patch) :
    (∃ i u, Evidence i j h s pre b z m raw u r ∧ u.reloc.writes = ps) ↔
      ps.Perm t.reloc.writes := by
  constructor
  · rintro ⟨i,u,other,rfl⟩
    obtain ⟨_,ok,_,_,perm⟩ := replay e i j
    obtain ⟨rfl,_⟩ := PhaseProof.unique ok other
    exact perm
  · intro perm
    have ⟨placed,x,_,sel,run,done,_⟩ := e
    have ok := sel.safe placed
    have normal := (PhaseMachine.run_iff ok).mp run
    have pp : ps.Perm (tape x b).writes := by
      rw [normal] at perm
      exact perm.trans (o.permutation _)
    obtain ⟨i,chosen⟩ := LiveInstall.realizes pp
    obtain ⟨u,cert,_⟩ := replay e i j
    refine ⟨_,_,cert,?_⟩
    obtain ⟨_,_,_,again,later,_⟩ := cert
    cases Option.some.inj (Option.some.inj ((PhaseFiles.parse_iff.mpr again).symm.trans
      (PhaseFiles.parse_iff.mpr sel)))
    obtain ⟨a,c,ready⟩ := done
    rw [normal] at ready
    change (o.plan (tape x b)).stop = _ at ready
    rw [stop] at ready
    rw [(PhaseMachine.run_iff ok).mp later]
    simp only [PhaseMachine.result,LiveInstall.Order.plan,ready,chosen]

theorem multiple (e : Evidence o v h s pre b z m raw t r) :
    2 ≤ t.reloc.writes.length ∧ Separate t.reloc.writes := by
  obtain ⟨placed,x,_,sel,run,⟨a,c,ready⟩,_⟩ := e
  have ok := sel.safe placed
  refine ⟨?_,(List.pairwise_append.mp (PhaseDelta.separated ok run)).2.1⟩
  cases sel with
  | single base _ _ file _ =>
    rw [(PhaseStop.single_ready base file ok run ready).length_eq]
    simp [AliasPlacement.patches]
  | dual base _ _ file extra _ =>
    rw [(PhaseStop.dual_ready base file extra ok run ready).length_eq]
    simp [OwnerPlacement.patches]

/-- No single list, however obtained, can be exact for all runs
compatible with these same measured inputs and their client report. -/
theorem no_recovery (e : Evidence o v h s pre b z m raw t r) :
    ¬ ∃ ps, ∀ i u, Evidence i v h s pre b z m raw u r → u.reloc.writes = ps := by
  rintro ⟨ps,exactly⟩
  obtain ⟨size,apart⟩ := multiple e
  have actual := exactly o t e
  rw [actual] at size apart
  match ps with
  | [] | [_] => simp at size
  | p :: q :: tail =>
    have perm : (q :: p :: tail).Perm t.reloc.writes := by rw [actual]; exact List.Perm.swap _ _ _
    obtain ⟨i,u,other,swapped⟩ := (orders_iff e v _).mpr perm
    have eq := (List.cons.inj ((exactly i u other).symm.trans swapped)).1
    have disj := (List.pairwise_cons.mp apart).1 q (by simp)
    rw [eq] at disj
    unfold DataMemory.Apart at disj
    omega

end AbiLean.PhaseLimits
