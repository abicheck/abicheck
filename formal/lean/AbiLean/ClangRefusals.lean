import AbiLean.ClangOptions

namespace AbiLean.ClangRefusals

open ClangOptions

abbrev Cell := Fin 3 × Row

def pairs : List String := ["dispatch", "c-inline", "libstdcxx"]

def mode (pair : Fin 3) : Mode :=
  if pair.val = 0 then .simple else if pair.val = 1 then .macro else .dual

def key (cell : Cell) : Cell := (cell.1, representative (mode cell.1) cell.2)

def refuses (cell : Cell) : Bool := decide ((key cell).2.2 ≠ .baseline)

def missingImport (cell : Cell) : Bool := effective cell.2.1 || effective cell.2.2

def basis : List Cell :=
  (List.finRange 3).flatMap fun pair =>
    ((ClangOptions.basis (mode pair)).map fun row => (pair, row)).filter refuses

private def histories : List History := [.baseline, .variant, .cancel, .reenable]

def domain : List Cell :=
  (List.finRange 3).flatMap fun pair =>
    histories.flatMap fun a => histories.map fun b => (pair, a, b)

def multiplicity (cell : Cell) : Nat :=
  domain.countP fun raw => refuses raw && decide (key raw = cell)

theorem projection (c : Cell) :
    refuses c = true → key c ∈ basis ∧ missingImport (key c) = missingImport c := by
  obtain ⟨p, a, b⟩ := c
  cases a <;> cases b <;> revert p <;> decide

theorem size : basis.length = 10 := by decide

theorem counts :
    domain.countP (fun c => refuses c && missingImport c) = 28 ∧
    domain.countP (fun c => refuses c && !missingImport c) = 4 := by decide

theorem minimum (schedule : List Cell)
    (covered : ∀ c, refuses c = true → key c ∈ schedule.map key) :
    10 ≤ schedule.length := by
  have unique : basis.Nodup := by decide +kernel
  have subset : basis ⊆ schedule.map key := by
    rintro ⟨p,a,b⟩ member
    have valid : ∀ (p : Fin 3) (a b : History),
        (p,a,b) ∈ basis → refuses (p,a,b) = true ∧ key (p,a,b) = (p,a,b) := by
      intro p a b
      cases a <;> cases b <;> revert p <;> decide
    obtain ⟨guarded, fixed⟩ := valid p a b member
    simpa only [fixed] using covered (p,a,b) guarded
  simpa only [size, List.length_map] using PackIndexing.required_length _ _ unique subset

end AbiLean.ClangRefusals
