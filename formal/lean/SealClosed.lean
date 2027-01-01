/- SPDX-License-Identifier: Apache-2.0 -/
import SealMinimum
import SealExamples
import AbiLean.SealContract

/-!
# What a visible startup history can and cannot certify

Ten address-free sequences suffice, and each occurs for a single frozen
client. The same sequence can precede any pair of 32-bit return values.
-/
namespace AbiLean.SealClosed
open SealAtlas SealProjection SealCertificate
open SealDomain (Domain)
open AliasWitness (host)
open AliasModel (success)
open OwnerPlacement (Bases Placed)
open OwnerPath (Search)
open OwnerLoss (Witness ExitWitness)
open OwnerModel (Report)
open PageModel (Mode normal)
open PhaseCheck (Policy)
open RelayFiles (File)
open SealScript (Mark)

variable {x y z : Nat} {b : Bases} {v : Policy} {ev : List Mark}

theorem attain (placed : Placed b) (debug : z < 2^64) (v : Policy) (m : Mode) (k : Kind) :
    ∃ s pre r, Observed v host s pre b z m (encode k) r := by
  obtain ⟨s,pre,i,hit,rfl⟩ := SealExamples.all_kinds k placed debug
  obtain ⟨_,obs⟩ := total placed hit v m
  exact ⟨_,_,_,obs⟩

theorem realized_iff (placed : Placed b) (debug : z < 2^64) (v : Policy) (m : Mode) :
    ev ∈ patterns ↔ ∃ s pre r, Observed v host s pre b z m ev r := by
  constructor
  · intro mem
    obtain ⟨k,_,rfl⟩ := List.mem_map.mp mem
    exact attain placed debug v m k
  · rintro ⟨_,_,_,obs⟩
    exact upper placed obs

theorem lower (placed : Placed b) (debug : z < 2^64) (v : Policy) (m : Mode)
    {logs : List (List Mark)}
    (all : ∀ s pre ev r, Observed v host s pre b z m ev r → ev ∈ logs) :
    10 ≤ logs.length := by
  rw [← ten.1]
  apply FiniteViews.cardinality ten.2
  intro e mem
  obtain ⟨_,_,_,obs⟩ := (realized_iff placed debug v m).mp mem
  exact all _ _ _ _ obs

/-- Choose the replacement before placement, debugger pointer and visit
policy. Every result occurs with exactly the same address-free marks. -/
theorem all_pairs (small : x < 2^32) (fits : y < 2^32) :
    ∃ s, ∀ b, Placed b → ∀ z, z < 2^64 → ∀ v,
      ∃ r, Observed v host s none b z normal (encode .single) r ∧ r.event = success x y := by
  obtain ⟨s,old,dom⟩ := SealMinimum.all_pairs small fits
  refine ⟨s,?_⟩
  intro b placed z debug v
  obtain ⟨r,run,eq⟩ := old b placed z debug LiveInstall.normal v
  obtain ⟨ev,obs⟩ := (previous_iff placed (dom b placed z debug) LiveInstall.normal).mpr run
  rcases SealContract.success placed obs eq with ⟨_,rfl⟩|⟨impossible,_⟩
  · exact ⟨_,obs,eq⟩
  · contradiction

theorem necessary (placed : Placed b) (debug : z < 2^64) (v : Policy)
    {labels : List AliasContract.Cause}
    (full : ∀ s pre m, Domain host s pre b z →
      (¬ ∃ r, Execution v host s pre b z m r ∧ r.event = .returned 7 11 123) →
      ∃ k ∈ labels, Witness host s pre m 7 11 k) : 30 ≤ labels.length := by
  apply SealMinimum.necessary placed debug LiveInstall.normal v
  intro s pre m dom broken
  apply full s pre m dom
  simp only [previous_iff placed dom LiveInstall.normal]
  exact broken

theorem exit_necessary (placed : Placed b) (debug : z < 2^64) (v : Policy)
    {labels : List AliasExit.Cause}
    (full : ∀ s pre m, Domain host s pre b z →
      (¬ ∃ r x y, Execution v host s pre b z m r ∧ r.event = .returned x y 123) →
      ∃ k ∈ labels, ExitWitness host s pre m 7 11 k) : 23 ≤ labels.length := by
  apply SealMinimum.exit_necessary placed debug LiveInstall.normal v
  intro s pre m dom broken
  apply full s pre m dom
  simp only [previous_iff placed dom LiveInstall.normal]
  exact broken

end AbiLean.SealClosed
