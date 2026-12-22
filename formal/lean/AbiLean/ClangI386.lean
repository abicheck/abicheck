import AbiLean.ClangOptions

namespace AbiLean.ClangI386

open ClangOptions (History effective single)

/-- Return-mode and stack-cleanup histories, plus double alignment. -/
abbrev Cell := History × History × Bool

def key (c : Cell) : Bool × Bool × Bool :=
  (effective c.1, effective c.2.1, c.2.2)

def representative (c : Cell) : Cell :=
  (single (effective c.1), single (effective c.2.1), c.2.2)

def basis : List Cell :=
  (ClangOptions.basis .simple).flatMap fun (a,b) => [(a,b,false), (a,b,true)]

theorem projection (c : Cell) :
    representative c ∈ basis ∧ key (representative c) = key c := by
  obtain ⟨a,b,d⟩ := c
  cases a <;> cases b <;> cases d <;> decide

theorem cardinality : basis.length = 8 := by decide

/-- The full compiled replay checks that all four histories for each
    effective key agree on both checker channels and provider evidence. -/
theorem preserves {α : Type} (observe : Cell → α)
    (checked : ∀ c, observe c = observe (representative c)) (c : Cell) :
    observe c ∈ basis.map observe :=
  List.mem_map.mpr ⟨_, (projection c).1, (checked c).symm⟩

theorem minimum {α : Type} (observe : Cell → α)
    (separates : ∀ a b, observe a = observe b → key a = key b)
    (s : List Cell) (covers : ∀ c, observe c ∈ s.map observe) :
    8 ≤ s.length := by
  have unique : (basis.map key).Nodup := by decide
  have subset : basis.map key ⊆ s.map key := by
    intro k hk
    obtain ⟨c, _, rfl⟩ := List.mem_map.mp hk
    obtain ⟨p, hp, eq⟩ := List.mem_map.mp (covers c)
    exact List.mem_map.mpr ⟨p, hp, separates _ _ eq⟩
  simpa only [List.length_map, cardinality] using PackIndexing.required_length _ _ unique subset

end AbiLean.ClangI386
