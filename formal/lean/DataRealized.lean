/- SPDX-License-Identifier: Apache-2.0 -/
import DataWitness
import AbiLean.DataContract
import AbiLean.DataBound

/-! Every label is necessary with these local witness meanings for
one frozen host. Dropping the upper bytes conflates actual executions. -/
namespace AbiLean.DataWitness
open DataFiles DataAgreement DataContract
open RelayFiles (File)

theorem original : Seen host baseline (.returned 7 11) :=
  inspect_iff.mp baseline_ok

private theorem exhibit {f : Option File} {e : Event} {k : Cause}
    (check : inspect host f = some e) (atEvent : At 7 e k) :
    ∃ c, Domain host c ∧ Witness host baseline c k :=
  ⟨f,domain_iff.mpr ⟨_,check⟩,(witness_iff original (inspect_iff.mp check)).mpr atEvent⟩

theorem realized : ∀ k ∈ catalog, ∃ c, Domain host c ∧ Witness host baseline c k := by
  intro k mem
  simp only [catalog,List.mem_cons,List.not_mem_nil,or_false] at mem
  rcases mem with rfl | rfl | rfl | rfl | rfl | rfl | rfl
  · exact exhibit missingDependency_ok trivial
  · exact exhibit wrongVersion_ok trivial
  · exact exhibit missingSymbol_ok trivial
  · exact exhibit changedPointee_ok (show DataBytes.Digit 7 13 0 by decide)
  · exact exhibit collision_ok (show DataBytes.Digit 7 263 1 by decide)
  · exact exhibit byteTwo_ok (show DataBytes.Digit 7 65543 2 by decide)
  · exact exhibit byteThree_ok (show DataBytes.Digit 7 16777223 3 by decide)

theorem necessary {labels : List Cause}
    (full : ∀ c, Domain host c → ¬ Keeps host c 7 11 →
      ∃ k ∈ labels, Witness host baseline c k) : 7 ≤ labels.length := by
  rw [← size.1]
  apply FiniteViews.cardinality size.2
  intro k mem
  obtain ⟨c,dom,w⟩ := realized k mem
  obtain ⟨l,hit,z⟩ := full c dom ((loss original dom).mpr ⟨k,mem,w⟩)
  exact (unique original dom w z).symm ▸ hit

theorem one_byte_collision :
    (∀ i, baselineRaw.toList[i]? ≠ collisionRaw.toList[i]? ↔ i = 4097) ∧
    Bindable host collision ∧ ¬ Keeps host collision 7 11 ∧
    ∀ b, DataPlacement.Placed b →
      DataRun.Runs host baseline b 7 11 123 ∧ DataRun.Runs host collision b 263 11 123 := by
  have changed := inspect_iff.mp collision_ok
  refine ⟨collision_only.diff,bindable_iff.mpr ⟨_,_,changed⟩,?_,?_⟩
  · intro kept
    cases changed.unique (keeps_iff.mp kept)
  · intro b ok
    exact ⟨(DataRun.runs_iff ok).mpr ⟨baseline_ok,by decide⟩,
      (DataRun.runs_iff ok).mpr ⟨collision_ok,by decide⟩⟩

theorem explicit_addend :
    (∀ i, baselineRaw.toList[i]? ≠ initialOnlyRaw.toList[i]? ↔ i = 4104) ∧
    (∀ i, baselineRaw.toList[i]? ≠ addendOnlyRaw.toList[i]? ↔ i = 552) ∧
    Keeps host initialOnly 7 11 ∧ Keeps host addendOnly 11 11 ∧
    Keeps host changedPointer 11 11 ∧ Keeps host sameValue 7 11 :=
  ⟨initialOnly_only.diff,addendOnly_only.diff,keeps_iff.mpr (inspect_iff.mp initialOnly_ok),
    keeps_iff.mpr (inspect_iff.mp addendOnly_ok),keeps_iff.mpr (inspect_iff.mp changedPointer_ok),
    keeps_iff.mpr (inspect_iff.mp sameValue_ok)⟩

#print axioms realized
#print axioms necessary
#print axioms one_byte_collision
#print axioms explicit_addend
end AbiLean.DataWitness
