/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealLookup

/-!
# Eager startup with hidden orders even at a partial stop

At each index, decode from the current memory and the cache. Apply
the proposed order to the writes before the first unsatisfied demand.
An external event trace will constrain which orders are admissible.
-/
namespace AbiLean.SealLoop
open PhaseData PhaseFrame SealLookup
open OwnerPlacement (Bases)
open PhaseSchedule (Visit)
open LiveInstall (Order normal)
open LiveLoop (Tape)
open LivePlan (Status)
open DataPlan (Patch applyAll)
open PhaseMachine (Trace)
open OwnerModel (Report)
open PageModel (Mode)

variable {x : Inputs} {b : Bases} {z : Nat} {o : Order} {v : Visit}
  {ps : List Patch} {s : Status} {t : Trace} {r : Report} {m : Mode}

def read (o : Order) (v : Visit) (x : Inputs) (b : Bases) : PhaseLoop.Read Status :=
  fun n mem => (refresh x b (v n) mem).map fun y =>
    ⟨o.arrange (writes y b (choose y)),(choose y).stop⟩

def Run (o : Order) (v : Visit) (x : Inputs) (b : Bases) (z : Nat) (t : Trace) :=
  ∃ cache, PhaseCache.prepare x b z = some (t.setup,cache) ∧
    PhaseLoop.Run (read o v cache b) (applyAll (initial x b) t.setup)
      0 t.reloc.writes t.reloc.stop

theorem identity (w : Tape Status) : normal.plan w = w := by
  cases w with
  | mk _ s => cases s <;> rfl

def result (o : Order) (x : Inputs) (b : Bases) (z : Nat) : Trace :=
  ⟨updates x b z,⟨o.arrange (tape x b).writes,(tape x b).stop⟩⟩

theorem fresh (ok : Safe x b z) (o : Order) (v : Visit)
    (front rest : List Patch) (eq : (result o x b z).reloc.writes = front ++ rest) :
    read o v x b front.length (applyAll (applyAll (initial x b) (updates x b z)) front) =
      some (result o x b z).reloc := by
  have fits := ok.valid.fits b normal
  rw [identity] at fits
  have checked := PhaseSchedule.safe ok (fits.perm (o.perm _)) v
  rw [read,PhaseSchedule.reload ok.valid ok.placed checked eq,result,matches_tape ok.valid]
  rfl

theorem run_iff (ok : Safe x b z) : Run o v x b z t ↔ t = result o x b z := by
  constructor
  · rintro ⟨cache,prepared,steps⟩
    obtain ⟨a,c⟩ := Prod.mk.inj (Option.some.inj (prepared.symm.trans (PhaseCache.prepare_eq ok)))
    rw [a,c] at steps
    obtain ⟨w,s⟩ := (PhaseLoop.run_iff (fresh ok o v)).mp steps
    apply (PhaseMachine.Trace.mk.injEq ..).mpr
    exact ⟨a, (LiveLoop.Tape.mk.injEq ..).mpr ⟨w,s⟩⟩
  · rintro rfl
    exact ⟨_,PhaseCache.prepare_eq ok,PhaseLoop.run (fresh ok o v)⟩

theorem finite (ok : Safe x b z) (o : Order) (v : Visit) :
    ¬ PhaseLoop.Infinite (read o v x b) (applyAll (initial x b) (updates x b z)) 0 :=
  (PhaseLoop.run (fresh ok o v)).finite

theorem realizes (ok : Safe x b z) (v : Visit) (ps : List Patch) :
    ps.Perm (tape x b).writes ↔
      ∃ o, Run o v x b z ⟨updates x b z,⟨ps,(tape x b).stop⟩⟩ := by
  constructor
  · intro perm
    obtain ⟨i,eq⟩ := LiveInstall.realizes perm
    exact ⟨i,(run_iff ok).mpr (by rw [result,eq])⟩
  · rintro ⟨i,h⟩
    have eq := congrArg (fun a => a.reloc.writes) ((run_iff ok).mp h)
    exact List.Perm.trans (List.Perm.of_eq eq) (i.perm _)

/-- The previous machine only changes orders for successful lookups.
On refusals both machines preserve the refusal and all committed words. -/
theorem preserves (ok : Safe x b z) (run : Run o v x b z t) :
    let old := PhaseMachine.result o x b z
    PhaseMachine.Run o v x b z old ∧ t.stores.Perm old.stores ∧
      t.reloc.stop = old.reloc.stop ∧ applyAll (initial x b) t.stores =
        applyAll (initial x b) old.stores := by
  have orig : PhaseMachine.Run o v x b z (PhaseMachine.result o x b z) :=
    (PhaseMachine.run_iff ok).mpr rfl
  rw [(run_iff ok).mp run]
  have perm : (result o x b z).stores.Perm (PhaseMachine.result o x b z).stores :=
    ((o.perm _).trans (o.permutation _).symm).append_left _
  refine ⟨orig,perm,?_,(PhaseDelta.snapshot ok orig perm.symm).symm⟩
  simp only [result,PhaseMachine.result,LiveInstall.Order.plan]
  split <;> rfl

theorem outcome (ok : Safe x b z) (run : Run o v x b z t) :
    PhaseStop.finish x b m r t ↔ PhaseStop.finish x b m r (PhaseMachine.result o x b z) := by
  rw [(run_iff ok).mp run]
  unfold result PhaseMachine.result
  generalize eq : tape x b = plan
  rcases plan with ⟨ws,s⟩
  cases s
  all_goals cases he : x.extra <;>
    simp only [PhaseStop.finish,he,LiveInstall.Order.plan,LiveExecution.finish]

end AbiLean.SealLoop
