/- SPDX-License-Identifier: Apache-2.0 -/
import PhaseMinimum
import AbiLean.PhaseLimits
import AbiLean.PhaseExists

/-!
# Non-vacuity of the capture contract

A modeled return has a complete capture at the same addresses. All
permitted orders can use that one byte stream. These are statements
of representability in the model, not existential claims about ASLR
or about the circumstances under which an observer actually runs.
-/
namespace AbiLean.PhaseTotal
open PhaseProof PhaseCertificate
open OwnerPlacement (Bases Placed)
open PhaseCheck (Policy)
open LiveInstall (Order)
open AliasFiles (Host)
open OwnerPath (Search)
open RelayFiles (File)
open OwnerModel (Report)
open PageModel (Mode)
open PhaseData (Inputs)

variable {o : Order} {v : Policy} {h : Host} {s : Search} {pre : Option File}
  {b : Bases} {z : Nat} {m : Mode} {r : Report} {x y status : Nat}

private theorem linked {i : Inputs} {t : PhaseMachine.Trace}
    (finish : PhaseStop.finish i b m r t) (event : r.event = .returned x y status) :
    ∃ a c, t.reloc.stop = .ready a c := by
  cases stop : t.reloc.stop with
  | ready a c => exact ⟨_,_,rfl⟩
  | _ =>
    unfold PhaseStop.finish at finish
    split at finish <;> simp only [stop,LiveExecution.finish] at finish <;>
      rw [finish] at event <;> contradiction

theorem produced (placed : Placed b) (debug : z < 2^64)
    (run : Execution o v h s pre m b z r) (event : r.event = .returned x y status) :
    ∃ raw t, Evidence o v h s pre b z m raw t r := by
  obtain ⟨tr,i,sel,exec⟩ := run
  cases i with
  | none =>
    cases tr with
    | none => rw [Local] at exec; rw [exec] at event; contradiction
    | some _ => exact False.elim exec
  | some i =>
    cases tr with
    | none => exact False.elim exec
    | some t =>
      rw [Local] at exec
      obtain ⟨raw,rs,format,coverage,bytes⟩ := PhaseExists.stream (sel.safe placed) debug t
      exact ⟨raw,t,placed,i,rs,sel,exec.1,linked exec.2 event,exec.2,format,coverage,bytes⟩

theorem returns_iff (placed : Placed b) (debug : z < 2^64)
    (event : r.event = .returned x y status) :
    Execution o v h s pre m b z r ↔
      ∃ raw t, verify o v h s pre b z m raw = some (t,r) := by
  simp only [verify_iff]
  constructor
  · exact fun run => produced placed debug run event
  · rintro ⟨_,_,_,_,_,sel,steps,_,finish,_⟩
    exact ⟨some _,_,sel,steps,finish⟩

theorem all_pairs (a : x < 2^32) (c : y < 2^32) :
    ∃ s, ∀ b, Placed b → ∀ z, z < 2^64 → ∃ raw r,
      r.event = AliasModel.success x y ∧
      ∀ o v, ∃ t, verify o v AliasWitness.host s none b z PageModel.normal raw = some (t,r) := by
  obtain ⟨s,all⟩ := PhaseMinimum.all_pairs a c
  refine ⟨s,?_⟩
  intro b placed z debug
  obtain ⟨r,run,hit⟩ := all b placed z debug LiveInstall.normal PhaseCheck.ordinary
  unfold AliasModel.success at hit
  obtain ⟨raw,t,evidence⟩ := produced placed debug run hit
  refine ⟨raw,r,hit,?_⟩
  intro o v
  obtain ⟨_,other,_⟩ := PhaseLimits.replay evidence o v
  exact ⟨_,verify_iff.mpr other⟩

end AbiLean.PhaseTotal
