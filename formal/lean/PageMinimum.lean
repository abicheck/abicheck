/- SPDX-License-Identifier: Apache-2.0 -/
import PageRealized
import AbiLean.PageGroups

/-! Reusing each installation for several policies. Four witnesses
can replace normal representatives without losing any normal view. -/
namespace AbiLean.PageWitness
open PageModel PageGroups
open PageViews (Detail limit)
set_option maxRecDepth 30000
set_option maxHeartbeats 10000000

def seed : List Candidate := [bss4,file3,file2,file1]

theorem seed_good (detail : Detail) : Seed host detail seed := by
  obtain ⟨n0,d0⟩ := first_two bss4_ok
  obtain ⟨n1,d1⟩ := first_two file3_ok
  obtain ⟨n2,d2⟩ := first_two file2_ok
  obtain ⟨n3,d3⟩ := first_two file1_ok
  refine ⟨?_,?_,?_⟩
  · intro c mem
    simp only [seed,List.mem_cons,List.not_mem_nil,or_false] at mem
    rcases mem with rfl | rfl | rfl | rfl
    · exact domain_iff.mpr ⟨_,n0⟩
    · exact domain_iff.mpr ⟨_,n1⟩
    · exact domain_iff.mpr ⟨_,n2⟩
    · exact domain_iff.mpr ⟨_,n3⟩
  · simp only [seed,List.map_cons,List.map_nil,n0,n1,n2,n3]
    cases detail <;> decide
  · intro k lt
    rcases (show k = 0 ∨ k = 1 ∨ k = 2 ∨ k = 3 by omega) with rfl | rfl | rfl | rfl
    · exact ⟨bss4,by simp [seed],_,_,_,inspect_iff.mp d0⟩
    · exact ⟨file3,by simp [seed],_,_,_,inspect_iff.mp d1⟩
    · exact ⟨file2,by simp [seed],_,_,_,inspect_iff.mp d2⟩
    · exact ⟨file1,by simp [seed],_,_,_,inspect_iff.mp d3⟩

theorem group_minimum (d : Detail) :
    (∃ ss, Covers host d (Domain host) ss ∧ ss.length = limit d - 10) ∧
    ∀ ss, Covers host d (Domain host) ss → limit d - 10 ≤ ss.length :=
  PageGroups.minimum (onto d) (seed_good d)

#print axioms group_minimum
end AbiLean.PageWitness
