/- SPDX-License-Identifier: Apache-2.0 -/
import Init

/-! Finite observational covers for arbitrary sets of inputs. -/
namespace AbiLean.FiniteViews

variable {α β : Type}

def Views (seen : α → β → Prop) (xs : α → Prop) (v : β) : Prop :=
  ∃ x, xs x ∧ seen x v

/-- Pick an existing input for each actually realized view, without
requiring decidable membership of an arbitrary deployment set. -/
theorem choose_views (seen : α → β → Prop) (xs : α → Prop) (vs : List β) :
    ∃ ss : List α, ss.length ≤ vs.length ∧ (∀ s ∈ ss, xs s) ∧
      ∀ v ∈ vs, Views seen xs v → Views seen (· ∈ ss) v := by
  induction vs with
  | nil => exact ⟨[],by simp,by simp,by simp⟩
  | cons v vs ih =>
    obtain ⟨ss,len,sub,cover⟩ := ih
    by_cases occurs : Views seen xs v
    · obtain ⟨s,mem,w⟩ := occurs
      refine ⟨s::ss,by simpa using len,by simpa [mem] using sub,?_⟩
      intro u hu hit
      rcases List.mem_cons.mp hu with rfl | tail
      · exact ⟨s,List.mem_cons_self _ _,w⟩
      obtain ⟨t,ht,obs⟩ := cover u tail hit
      exact ⟨t,List.mem_cons_of_mem _ ht,obs⟩
    · refine ⟨ss,by simp; omega,sub,?_⟩
      intro u hu hit
      rcases List.mem_cons.mp hu with rfl | tail
      · exact (occurs hit).elim
      exact cover u tail hit

theorem cardinality [DecidableEq β] {vs ws : List β} (distinct : vs.Nodup)
    (included : ∀ x ∈ vs, x ∈ ws) : vs.length ≤ ws.length := by
  induction vs generalizing ws with
  | nil => simp
  | cons x xs ih =>
    obtain ⟨fresh,rest⟩ := List.nodup_cons.mp distinct
    have inside := included x (by simp)
    have tail : xs.length ≤ (ws.erase x).length := by
      apply ih rest
      intro y mem
      have ne : y ≠ x := fun e => fresh (e ▸ mem)
      exact (List.mem_erase_of_ne ne).mpr (included y (List.mem_cons_of_mem _ mem))
    rw [List.length_erase_of_mem inside] at tail
    have pos : 0 < ws.length := List.length_pos_of_mem inside
    rw [List.length_cons]
    omega

end AbiLean.FiniteViews
