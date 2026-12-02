import AbiLean.PackIndexing

namespace AbiLean.ConditionalExplicit

/-- False spellings use unary negation; the canonical examples exercise it. -/
structure Row where
  conversion : Bool
  oldExplicit : Bool
  newExplicit : Bool
  oldLiteral : Bool
  newLiteral : Bool
  implicitClient : Bool
  deriving DecidableEq

def accepts (explicitSpec implicitClient : Bool) : Bool :=
  !(explicitSpec && implicitClient)

def observed (row : Row) : Bool × Bool × Bool × Bool × Bool :=
  (row.conversion, row.oldExplicit, row.newExplicit,
   accepts row.oldExplicit row.implicitClient, accepts row.newExplicit row.implicitClient)

def keepClient (oldExplicit newExplicit implicitClient : Bool) : Bool :=
  !implicitClient || oldExplicit || newExplicit

def representative (row : Row) : Row :=
  { row with oldLiteral := false, newLiteral := false,
             implicitClient := row.implicitClient && (row.oldExplicit || row.newExplicit) }

theorem preserves (row : Row) : observed (representative row) = observed row := by
  obtain ⟨_, a, b, _, _, c⟩ := row
  cases a <;> cases b <;> cases c <;> rfl

def reference : List Row :=
  [false, true].flatMap fun form =>
    [false, true].flatMap fun oldState =>
      [false, true].flatMap fun newState =>
        [false, true].flatMap fun oldLiteral =>
          [false, true].flatMap fun newLiteral =>
            [false, true].map fun implicitClient =>
              ⟨form, oldState, newState, oldLiteral, newLiteral, implicitClient⟩

def canonical : List Row :=
  reference.filter fun row =>
    !row.oldLiteral && !row.newLiteral &&
      keepClient row.oldExplicit row.newExplicit row.implicitClient

private theorem representative_mem (row : Row) : representative row ∈ canonical := by
  obtain ⟨form, a, b, _, _, c⟩ := row
  change (⟨form, a, b, false, false, c && (a || b)⟩ : Row) ∈ canonical
  cases form <;> cases a <;> cases b <;> cases c <;> decide

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  rw [← preserves row]
  exact List.mem_map_of_mem observed (representative_mem row)

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    14 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro pair member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  have size : (canonical.map observed).length = 14 := rfl
  simpa [size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

theorem canonical_size : canonical.length = 14 := rfl
theorem reference_size : reference.length = 64 := rfl

end AbiLean.ConditionalExplicit
