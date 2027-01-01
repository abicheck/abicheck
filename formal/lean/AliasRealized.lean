/- SPDX-License-Identifier: Apache-2.0 -/
import AliasWitness
import AbiLean.AliasCertificate
import AbiLean.AliasBasis
import AbiLean.AliasProbes

/-!
# ELF realizations of aliasing and loss of information

One frozen executable and two frozen PIC readers. The normal pair can
stay fixed when a fault changes, or both returns can change with one
edited byte. Disjoint file-backed reads realize all 64 bits.
-/
namespace AbiLean.AliasWitness
open AliasModel AliasReach AliasBasis
open AliasExecution (Runs runs_iff)
open PageModel (normal modes)
open PagePlacement (Placed)
open RelayFiles (File)
set_option maxHeartbeats 50000000
set_option maxRecDepth 60000

theorem baseline : AliasContract.Keeps host disjoint normal 7 11 :=
  normal_of_row disjoint_ok

theorem identical_seed : Seed host 12284 12284 :=
  certify (normal_of_row equal_ok) (cut := 4096) (by decide +kernel)

theorem overlap_seed : Seed host 12284 12286 :=
  certify (normal_of_row overlap_ok) (cut := 4096) (by decide +kernel)

theorem split_seed : Seed host 12284 12288 :=
  certify (normal_of_row disjoint_ok) (cut := 4096) (by decide +kernel)

private theorem at_boundary {c : Option File} {x y : Nat} {event : Event} {es : List Event}
    (row : modes.map (inspect host c) = (Event.returned x y
      (NeededMachine.result x y % 256) :: event :: es).map some) :
    inspect host c ⟨none,some .protectedPage⟩ = some event := by
  simp only [modes,List.map_cons,List.cons.injEq] at row
  exact row.2.1

theorem correlation :
    (∀ v, v < 2^32 → Realized host 12284 12284 v v) ∧
    ¬ Realized host 12284 12284 7 13 ∧
    Realized host 12284 12288 7 13 := by
  refine ⟨fun _ fit => (diagonal identical_seed).mpr ⟨fit,rfl⟩,?_,?_⟩
  · intro cross
    exact (by decide : (7 : Nat) ≠ 13) ((diagonal identical_seed).mp cross).2
  · exact (independent split_seed (by left; decide)).mpr (by decide)

theorem shared_change (b : DataPlacement.Bases) (placed : Placed b) :
    OneByte overlapRaw overlapEditRaw 8190 0 1 ∧
    Runs host overlap normal b (.returned 7 720896 112) ∧
    Runs host overlapEdit normal b (.returned 65543 720897 113) ∧
    ¬ Realized host 12284 12286 7 720897 := by
  refine ⟨overlapEdit_only,(runs_iff placed).mpr ⟨normal_of_row overlap_ok,id⟩,
    (runs_iff placed).mpr ⟨normal_of_row overlapEdit_ok,id⟩,?_⟩
  rw [reachable_iff overlap_seed,AliasBytes.words_iff]
  decide

theorem masked_first (b : DataPlacement.Bases) (placed : Placed b) :
    OneByte disjointRaw maskedRaw 8188 7 23 ∧
    Runs host disjoint normal b (.returned 7 11 123) ∧
    Runs host masked normal b (.returned 23 11 123) ∧
    Runs host disjoint ⟨none,some .protectedPage⟩ b (.second 7 10 12288 0 .protectedPage) ∧
    Runs host masked ⟨none,some .protectedPage⟩ b (.second 23 10 12288 0 .protectedPage) :=
  ⟨masked_only,(runs_iff placed).mpr ⟨normal_of_row disjoint_ok,id⟩,
    (runs_iff placed).mpr ⟨normal_of_row masked_ok,id⟩,
    (runs_iff placed).mpr ⟨inspect_iff.mp (at_boundary disjoint_ok),id⟩,
    (runs_iff placed).mpr ⟨inspect_iff.mp (at_boundary masked_ok),id⟩⟩

theorem hidden_fault :
    AliasContract.Keeps host equal normal 7 7 ∧ AliasContract.Keeps host same normal 7 7 ∧
    ¬ AliasCertificate.Possible host equal (.second 7 10 12288 0 .protectedPage) ∧
    AliasCertificate.Possible host same (.second 7 10 12288 0 .protectedPage) := by
  have missing := at_boundary equal_ok
  refine ⟨normal_of_row equal_ok,normal_of_row same_ok,?_,
    AliasCertificate.possible_iff.mpr ⟨_,at_boundary same_ok⟩⟩
  intro reachable
  have seen := AliasModes.may_iff.mp (AliasCertificate.possible_iff.mp reachable)
  cases Option.some.inj (seen.symm.trans missing)

#print axioms identical_seed
#print axioms overlap_seed
#print axioms split_seed
#print axioms correlation
#print axioms shared_change
#print axioms masked_first
#print axioms hidden_fault

open AliasProbes (Separates boundary reconstruct)
open AliasCertificate (Possible)

/-- The old normal success can survive while a new possible fault appears. -/
theorem strict :
    (∀ e, Possible host equal e → Possible host same e) ∧
    ¬ (∀ e, Possible host same e → Possible host equal e) := by
  obtain ⟨one,two,absent,hit⟩ := hidden_fault
  refine ⟨(AliasProbes.preservation one.domain two.domain).mpr ?_,fun sub => absent (sub _ hit)⟩
  exact ⟨one.checked.trans two.checked.symm,.inl ((at_boundary equal_ok).trans one.checked.symm)⟩

/-- Even with a known reference and a freely chosen probe, an alternative
can agree on that probe and lose one of the reference events. -/
theorem blind (m : PageModel.Mode) :
    ∃ c, Domain host c ∧ inspect host same m = inspect host c m ∧
      ¬ (∀ e, Possible host same e → Possible host c e) := by
  obtain ⟨one,two,_,_⟩ := hidden_fault
  have a := reconstruct two.checked (at_boundary same_ok) m
  by_cases plain : m = normal
  · subst m
    exact ⟨equal,one.domain,two.checked.trans one.checked.symm,strict.2⟩
  · refine ⟨disjoint,baseline.domain,?_,?_⟩
    · rw [a,reconstruct baseline.checked (at_boundary disjoint_ok)]
      obtain ⟨s,q⟩ := m
      cases s <;> cases q <;> first | rfl | exact False.elim (plain rfl)
    · intro sub
      have eq := ((AliasProbes.preservation two.domain baseline.domain).mp sub).1
      rw [two.checked,baseline.checked] at eq
      cases eq

theorem probe_minimum :
    Separates host [normal,boundary] ∧
    ∀ ms, Separates host ms → 2 ≤ ms.length := by
  refine ⟨AliasProbes.two _,?_⟩
  intro ms sep
  have fail (m : PageModel.Mode) (only : ∀ t ∈ ms, t = m) : False := by
    obtain ⟨c,dom,agrees,loss⟩ := blind m
    have eq := (sep same c hidden_fault.2.1.domain dom).mpr
      (fun t mem => (only t mem).symm ▸ agrees)
    exact loss (fun e => (eq e).mp)
  match ms with
  | [] => exact False.elim (fail normal (by simp))
  | [m] => exact False.elim (fail m (by simp))
  | _ :: _ :: _ => simp

#print axioms strict
#print axioms blind
#print axioms probe_minimum
end AbiLean.AliasWitness
