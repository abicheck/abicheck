namespace AbiLean.ParameterInteractions

/-- A class retains the enclosing declarator and every type-changing choice.
    Spelling counts may depend on the class, as for array and reference forms. -/
def Cell {Key : Type} (alternates : Key → Nat) :=
  (key : Key) × Fin (alternates key + 1)

def representative {Key : Type} {alternates : Key → Nat}
    (cell : Cell alternates) : Cell alternates :=
  ⟨cell.1, ⟨0, Nat.zero_lt_succ _⟩⟩

/-- Once the compiler establishes correspondence with the type projection,
    selecting spelling zero preserves any observation of an ordered type pair.
    Nothing in the theorem equates two different classes or checker reports. -/
theorem covers_transition {Key Value : Type} {alternates : Key → Nat}
    (observe : Cell alternates → Cell alternates → Value)
    (byType : Key → Key → Value)
    (faithful : ∀ old new, observe old new = byType old.1 new.1)
    (old new : Cell alternates) :
    observe (representative old) (representative new) = observe old new := by
  rw [faithful, faithful]
  rfl

/-- One semantic axis can be omitted only where the observation is invariant
    across its levels in every other retained context. -/
theorem omission_criterion {Outer Level Value : Type}
    (observe : Outer → Level → Value) (baseline : Level) :
    (∀ context level, observe context level = observe context baseline) ↔
    (∀ context a b, observe context a = observe context b) := by
  constructor
  · intro same c a b
    exact (same c a).trans (same c b).symm
  · intro same c a
    exact same c a baseline

end AbiLean.ParameterInteractions
