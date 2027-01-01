/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealScript

/-!
# Realizations of an ordered startup log

Every block-compatible store list has a run on the evolving memory.
Its destination words and the stop are recovered by re-reading the
active objects. The program continues in the actual memory of that run.
-/
namespace AbiLean.SealRun
open SealOrder SealScript
open PhaseData (Inputs Valid tape initial)
open PhaseFiles (Selected)
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerModel (Report)
open PageModel (Mode)
open RelayFiles (File)
open PhaseCheck (Policy)
open DataPlan (applyAll Patch)
open PhaseFrame (Safe updates)
open LiveInstall (Order)

def WithCalls (v : Policy) (b : Bases) (z : Nat) (m : Mode) (es : Log) (r : Report) :
    Option Inputs → Prop
  | none => r = ⟨none,.dependency⟩
  | some x => ∃ o t, SealLoop.Run o (v x) x b z t ∧ t.reloc.writes = hidden es ∧
      PhaseStop.finish x b m r t

variable {x : Inputs} {b : Bases} {z : Nat} {v : Policy} {i : Option Inputs}
  {h : Host} {s : Search} {pre : Option File} {m : Mode} {r : Report} {es fs : Log}

theorem realization (ok : Safe x b z) (log : Realizes (script b (some x)) es) (v : Policy) :
    ∃ o, SealLoop.Run o (v x) x b z ⟨updates x b z,⟨hidden es,(tape x b).stop⟩⟩ :=
  (SealLoop.realizes ok _ _).mp (compatible ok.valid log)

theorem agreement (placed : Placed b) (sel : Selected h s pre b z i)
    (log : Realizes (script b i) es) :
    WithCalls v b z m es r i ↔ OwnerSearch.inspect h s pre m = some r := by
  cases i with
  | none =>
    have eq := PhaseCertificate.local_iff (o := LiveInstall.normal) (v := v)
      (m := m) (r := r) (t := none) placed sel
    simpa only [WithCalls,PhaseCertificate.Local,PhaseCheck.trace,true_and] using eq
  | some x =>
    have ok := sel.safe placed
    have aux (o : Order) (t : PhaseMachine.Trace) (run : SealLoop.Run o (v x) x b z t) :
        PhaseStop.finish x b m r t ↔ OwnerSearch.inspect h s pre m = some r := by
      have earlier := (SealLoop.preserves ok run).1
      have both := PhaseCertificate.local_iff (o := o) (v := v)
        (m := m) (r := r) (t := some (PhaseMachine.result o x b z)) placed sel
      rw [SealLoop.outcome ok run]
      simpa only [PhaseCertificate.Local,earlier,PhaseCheck.trace,
        PhaseMachine.drive_eq ok,Option.map_some,true_and] using both
    constructor
    · rintro ⟨o,t,steps,_,finish⟩
      exact (aux o t steps).mp finish
    · intro hit
      obtain ⟨o,steps⟩ := realization ok log v
      exact ⟨o,_,steps,rfl,(aux o _ steps).mpr hit⟩

def finalMemory (x : Inputs) (b : Bases) (z : Nat) (es : Log) :=
  applyAll (initial x b) (updates x b z ++ hidden es)

theorem same_bytes (ok : Safe x b z) (a : Realizes (script b (some x)) es)
    (c : Realizes (script b (some x)) fs) :
    finalMemory x b z es = finalMemory x b z fs := by
  have run : PhaseMachine.Run LiveInstall.normal (PhaseCheck.ordinary x) x b z
      ⟨updates x b z,tape x b⟩ :=
    (PhaseMachine.run_iff ok).mpr (by rw [PhaseMachine.result,SealLoop.identity])
  exact (PhaseDelta.snapshot ok run ((compatible ok.valid a).symm.append_left _)).symm.trans
    (PhaseDelta.snapshot ok run ((compatible ok.valid c).symm.append_left _))

theorem length_bound (valid : Valid x) (log : Realizes (script b (some x)) es) :
    (hidden es).length < 9 := by
  have upper := PhaseSchedule.limit valid LiveInstall.normal b
  rw [SealLoop.identity] at upper
  exact (compatible valid log).length_eq ▸ upper

end AbiLean.SealRun
