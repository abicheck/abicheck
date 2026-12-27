import AbiLean.ClangOptions

namespace AbiLean.ClangRecovery

open ClangOptions

def pairs : List String := ["scalar", "wide", "simd", "packing", "characters", "object-model"]
abbrev Cell := Fin 6 × Row

def gap (c : Cell) : Bool :=
  effective c.2.1 || (c.1.val < 4 && effective c.2.2)

def isPartial (c : Cell) : Bool :=
  c.1.val ≥ 4 && effective c.2.1 && effective c.2.2

def key (c : Cell) : Cell := (c.1, representative .simple c.2)

def basis : List Cell :=
  (List.finRange 6).flatMap fun pair =>
    ((ClangOptions.basis .simple).map fun row => (pair, row)).filter gap

private def histories : List History := [.baseline, .variant, .cancel, .reenable]

def domain : List Cell :=
  (List.finRange 6).flatMap fun pair =>
    histories.flatMap fun a => histories.map fun b => (pair, a, b)

def multiplicity (c : Cell) : Nat :=
  domain.countP fun x => gap x && decide (key x = c)

set_option maxRecDepth 4096 in
theorem gap_counts :
    domain.countP (fun c => gap c && !isPartial c) = 56 ∧
    domain.countP isPartial = 8 := by decide


theorem covers (c : Cell) (missing : gap c = true) : key c ∈ basis := by
  have retained : gap (key c) = true := by
    obtain ⟨p, a, b⟩ := c
    cases a <;> cases b <;>
      simp [gap, key, representative, single, effective, switches] at missing ⊢ <;> assumption
  have index : c.1.val < (List.finRange 6).length := by simp
  have member : c.1 ∈ List.finRange 6 := by simpa using List.getElem_mem index
  apply List.mem_flatMap.mpr
  refine ⟨c.1, member, List.mem_filter.mpr ⟨?_, retained⟩⟩
  exact List.mem_map.mpr ⟨_, chosen .simple c.2, rfl⟩

theorem size : basis.length = 16 := by decide

theorem unique : basis.Nodup := by decide +kernel

theorem minimum (selected : List Cell)
    (covered : ∀ c, gap c = true → key c ∈ selected.map key) : 16 ≤ selected.length := by
  have subset : basis ⊆ selected.map key := by
    intro c mem
    have valid : gap c = true ∧ key c = c := by
      obtain ⟨p, a, b⟩ := c
      have conditions : ∀ (p : Fin 6) (a b : History),
          (p, a, b) ∈ basis → gap (p, a, b) = true ∧ key (p, a, b) = (p, a, b) := by
        intro p a b
        cases a <;> cases b <;> revert p <;> decide
      exact conditions p a b mem
    simpa only [valid.2] using covered c valid.1
  simpa only [size, List.length_map] using PackIndexing.required_length _ _ unique subset

/-- Report disagreement among the projected arguments of matching translation units. -/
def contextConflict {α : Type} [DecidableEq α] : List α → Bool
  | [] => false
  | first :: rest => rest.any fun context => decide (context ≠ first)

theorem contextConflict_iff {α : Type} [DecidableEq α] (contexts : List α) :
    contextConflict contexts = true ↔
      ∃ a ∈ contexts, ∃ b ∈ contexts, a ≠ b := by
  cases contexts with
  | nil => simp [contextConflict]
  | cons first rest =>
    constructor
    · intro h
      obtain ⟨a, ha, different⟩ := List.any_eq_true.mp h
      exact ⟨a, List.mem_cons_of_mem _ ha, first, by simp, of_decide_eq_true different⟩
    · rintro ⟨a, ha, b, hb, different⟩
      apply List.any_eq_true.mpr
      by_cases ea : a = first
      · have eb : b ≠ first := fun eq => different (ea.trans eq.symm)
        exact ⟨b, (List.mem_cons.mp hb).resolve_left eb, decide_eq_true eb⟩
      · exact ⟨a, (List.mem_cons.mp ha).resolve_left ea, decide_eq_true ea⟩

theorem contextConflict_order_independent {α : Type} [DecidableEq α]
    {left right : List α} (same : left.Perm right) :
    contextConflict left = contextConflict right := by
  apply Bool.eq_iff_iff.mpr
  simp only [contextConflict_iff, same.mem_iff]

end AbiLean.ClangRecovery
