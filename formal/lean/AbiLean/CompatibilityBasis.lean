import AbiLean.FieldOffset

namespace AbiLean.CompatibilityBasis

/-- Unlike finite replay, the feasible domain need not be enumerated. Each
fault needs its own transfer argument. Equal ABI observations alone say
nothing about an extractor or checker fault on different input spellings. -/
theorem retains_faults {Cell Key Fault : Type}
    (feasible : Cell → Prop) (key : Cell → Key) (fails : Fault → Cell → Prop)
    (selected : List Cell)
    (valid : ∀ r ∈ selected, feasible r)
    (covers : ∀ c, feasible c → ∃ r ∈ selected, key r = key c)
    (transfer : ∀ f c, feasible c → ∀ r ∈ selected, key r = key c → fails f c → fails f r)
    (f : Fault) :
    (∃ c, feasible c ∧ fails f c) ↔ (∃ r ∈ selected, fails f r) := by
  constructor
  · rintro ⟨c, hc, failed⟩
    obtain ⟨r, hr, same⟩ := covers c hc
    exact ⟨r, hr, transfer f c hc r hr same failed⟩
  · rintro ⟨r, hr, failed⟩
    exact ⟨r, valid r hr, failed⟩

namespace ArrayAddress

/-- A2/A3: byte position of a fixed member relative to an array base.
Mathematical arithmetic only. A concrete client must establish bounds and
representability before accessing an element. -/
def address (offset stride i : Nat) : Nat := offset + i * stride

theorem probes_iff (a s b t : Nat) :
    (address a s 0 = address b t 0 ∧ address a s 1 = address b t 1) ↔
      (a = b ∧ s = t) := by
  simp only [address, Nat.zero_mul, Nat.add_zero, Nat.one_mul]
  constructor
  · rintro ⟨rfl, same⟩
    exact ⟨rfl, Nat.add_left_cancel same⟩
  · rintro ⟨rfl, rfl⟩
    exact ⟨rfl, rfl⟩

theorem all_indices_iff (a s b t : Nat) :
    (∀ i, address a s i = address b t i) ↔ (a = b ∧ s = t) := by
  constructor
  · intro same
    exact (probes_iff a s b t).mp ⟨same 0, same 1⟩
  · rintro ⟨rfl, rfl⟩ i
    rfl

/-- A fixed schedule must distinguish every pair of layouts in which a
one-byte field fits inside its element. The unit of cost is an index. -/
def Separates (indices : List Nat) : Prop :=
  ∀ a s b t : Nat, a < s → b < t →
    (∀ i ∈ indices, address a s i = address b t i) → a = b ∧ s = t

theorem two_suffice : Separates [0, 1] := by
  intro a s b t _ _ same
  exact (probes_iff a s b t).mp ⟨same 0 (by simp), same 1 (by simp)⟩

theorem minimum_indices (indices : List Nat) (covered : Separates indices) :
    2 ≤ indices.length := by
  cases indices with
  | nil =>
    have bad := covered 0 1 0 2 (by decide) (by decide) (by simp)
    omega
  | cons i tail =>
    cases tail with
    | nil =>
      -- Moving the field by i bytes cancels a unit stride decrease at i.
      have bad := covered 0 (i + 2) i (i + 1) (by omega) (by omega) (by
        intro j hj
        have eq : j = i := by simpa using hj
        subst j
        unfold address
        rw [Nat.zero_add]
        exact (Nat.mul_succ i (i + 1)).trans (Nat.add_comm _ _))
      omega
    | cons _ _ => simp

/- A different cost unit: transitions needed to expose two model faults.
Signedness, member identity and all other observations are held fixed. -/
structure Transition where
  oldOffset : Nat
  oldStride : Nat
  newOffset : Nat
  newStride : Nat

def changed (p : Transition) : Bool :=
  decide (p.oldOffset ≠ p.newOffset ∨ p.oldStride ≠ p.newStride)

theorem changed_iff (p : Transition) :
    changed p = true ↔ ∃ i, address p.oldOffset p.oldStride i ≠
      address p.newOffset p.newStride i := by
  rw [← Classical.not_forall, all_indices_iff]
  simp [changed]
  omega

/-- Connection to the field detector model under complete, correctly matched
bit evidence. The size comparison is for the array element. This says
nothing about extraction, a missing side, or downstream policy. -/
theorem observed_bits_iff (p : Transition) (field : FieldEvidence)
    (oldKnown : field.oldOff = some (8 * p.oldOffset))
    (newKnown : field.newOff = some (8 * p.newOffset)) :
    (fires field = true ∨ 8 * p.oldStride ≠ 8 * p.newStride) ↔
      ∃ i, address p.oldOffset p.oldStride i ≠ address p.newOffset p.newStride i := by
  rw [← changed_iff]
  simp [fires, oldKnown, newKnown, changed]
  omega

inductive Fault where
  | ignoreOffset
  | ignoreStride

def predicted (p : Transition) : Fault → Bool
  | .ignoreOffset => decide (p.oldStride ≠ p.newStride)
  | .ignoreStride => decide (p.oldOffset ≠ p.newOffset)

def DetectsBoth (tests : List Transition) : Prop :=
  ∀ f, ∃ p ∈ tests, predicted p f ≠ changed p

theorem detects_iff (tests : List Transition) :
    DetectsBoth tests ↔
      (∃ p ∈ tests, p.oldOffset ≠ p.newOffset ∧ p.oldStride = p.newStride) ∧
      (∃ p ∈ tests, p.oldOffset = p.newOffset ∧ p.oldStride ≠ p.newStride) := by
  have off (p : Transition) : predicted p .ignoreOffset ≠ changed p ↔
      p.oldOffset ≠ p.newOffset ∧ p.oldStride = p.newStride := by
    by_cases h : p.oldStride = p.newStride <;> simp [predicted, changed, h]
  have step (p : Transition) : predicted p .ignoreStride ≠ changed p ↔
      p.oldOffset = p.newOffset ∧ p.oldStride ≠ p.newStride := by
    by_cases h : p.oldOffset = p.newOffset <;> simp [predicted, changed, h]
  simp only [← off, ← step]
  constructor
  · exact fun h => ⟨h .ignoreOffset, h .ignoreStride⟩
  · rintro ⟨a, b⟩ f
    cases f
    · exact a
    · exact b

def witnesses : List Transition := [⟨0, 2, 1, 2⟩, ⟨0, 2, 0, 3⟩]

theorem two_transitions_suffice : DetectsBoth witnesses := by
  rw [detects_iff]
  simp [witnesses]

theorem witness_count : witnesses.length = 2 := by decide

theorem minimum_transitions (tests : List Transition) (detected : DetectsBoth tests) :
    2 ≤ tests.length := by
  obtain ⟨⟨p, hp, different, _⟩, ⟨q, hq, same, _⟩⟩ := (detects_iff tests).mp detected
  cases tests with
  | nil => simp at hp
  | cons x tail =>
    cases tail with
    | nil =>
      simp at hp hq
      subst p q
      contradiction
    | cons _ _ => simp

end ArrayAddress
end AbiLean.CompatibilityBasis
