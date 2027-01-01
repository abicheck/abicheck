/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealProjection

/-! Transfer both client contracts to the permission-sensitive machine.
A trace may have a different first disagreement than either return value.
Neither the ordinal position of a diagnostic nor a changed page address
occurs in the value and exit contracts. -/
namespace AbiLean.SealContract
open SealDomain (parse Domain previous)
open SealCertificate
open PhaseCheck (Policy)
open OwnerLoss (Witness ExitWitness)
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerModel (Report)
open RelayFiles (File)
open PageModel (Mode)
open SealScript (Mark)
open SealAtlas (encode classify)

variable {h : Host} {s s' : Search} {pre post : Option File} {b c : Bases}
    {z z' x y status : Nat} {v j : Policy} {m n : Mode} {r : Report}
    {ev : List Mark}

theorem domain (run : Execution v h s pre b z m r) : Domain h s pre b z := by
  obtain ⟨_,_,⟨_,sel,pages,_⟩,_⟩ := run
  exact ⟨_,sel,pages⟩

theorem pair_loss (p : Placed b) (q : Placed c) (v : Policy)
    (old : Execution j h s pre b z n r) (returned : r.event = .returned x y status)
    (dom : Domain h s' post c z') :
    (¬ ∃ w, Execution v h s' post c z' m w ∧ w.event = .returned x y status) ↔
      ∃ k ∈ AliasContract.catalog, Witness h s' post m x y k ∧
        ∀ l, Witness h s' post m x y l → k = l := by
  simp only [previous_iff q dom LiveInstall.normal]
  exact PhaseCertificate.pair_loss p q LiveInstall.normal v
    ((previous_iff p (domain old) LiveInstall.normal).mp old) returned (previous dom)

theorem exit_loss (p : Placed b) (q : Placed c) (v : Policy)
    (old : Execution j h s pre b z n r) (returned : r.event = .returned x y status)
    (dom : Domain h s' post c z') :
    (¬ ∃ w l k, Execution v h s' post c z' m w ∧ w.event = .returned l k status) ↔
      ∃ k ∈ AliasExit.catalog, ExitWitness h s' post m x y k ∧
        ∀ l, ExitWitness h s' post m x y l → k = l := by
  simp only [previous_iff q dom LiveInstall.normal]
  exact PhaseCertificate.exit_loss p q LiveInstall.normal v
    ((previous_iff p (domain old) LiveInstall.normal).mp old) returned (previous dom)

theorem success (p : Placed b) (obs : Observed v h s pre b z m ev r)
    (returned : r.event = .returned x y status) :
    (pre = none ∧ ev = encode .single) ∨
      (pre.isSome ∧ ∃ a c, ev = encode (.dual a c)) := by
  obtain ⟨es,⟨i,sel,_,log,_,calls⟩,rfl⟩ := obs
  rw [log.visible_eq]
  have eq := SealAtlas.factors b i
  unfold SealScript.marks at eq
  rw [eq]
  cases i with
  | none =>
    rw [SealRun.WithCalls] at calls
    rw [calls] at returned
    contradiction
  | some x =>
    obtain ⟨o,t,run,_,finish⟩ := calls
    have ok := sel.safe p
    have linked : ∃ a c, t.reloc.stop = .ready a c := by
      cases stop : t.reloc.stop with
      | ready a c => exact ⟨a,c,rfl⟩
      | _ =>
        unfold PhaseStop.finish at finish
        split at finish <;> simp only [stop,LiveExecution.finish] at finish <;>
          rw [finish] at returned <;> contradiction
    obtain ⟨a,c,status⟩ := linked
    rw [(SealLoop.run_iff ok).mp run,SealLoop.result,SealLookup.matches_tape ok.valid] at status
    change (SealLookup.choose x).stop = .ready a c at status
    simp only [classify,status]
    cases sel with
    | single _ _ empty _ _ => exact .inl ⟨empty,rfl⟩
    | dual _ _ prior _ _ _ => exact .inr ⟨by simp [prior],_,_,rfl⟩

end AbiLean.SealContract
