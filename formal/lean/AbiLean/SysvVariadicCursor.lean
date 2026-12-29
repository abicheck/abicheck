import AbiLean.SysvX87Transport

namespace AbiLean.SysvVariadicCursor
open SysvCallAllocation

inductive Payload
  | integer | double | mixed | extended
  deriving DecidableEq

def caller (s : State) : Payload → State
  | .integer => (step s .int).2
  | .double => (step s .fp).2
  | .mixed => (step s .intFp).2
  | .extended => (SysvX87Transport.place s .scalar).2

structure Cursor where
  gpOffset : Nat
  fpOffset : Nat
  overflow : Nat
  deriving DecidableEq

def cursor (s : State) : Cursor :=
  ⟨8 * s.gp, 48 + 16 * s.sse, s.stack⟩

def consume (c : Cursor) : Payload → Cursor
  | .integer => if c.gpOffset < 48 then { c with gpOffset := c.gpOffset + 8 }
                else { c with overflow := c.overflow + 1 }
  | .double => if c.fpOffset < 176 then { c with fpOffset := c.fpOffset + 16 }
               else { c with overflow := c.overflow + 1 }
  | .mixed => if c.gpOffset < 48 ∧ c.fpOffset < 176 then
                { c with gpOffset := c.gpOffset + 8, fpOffset := c.fpOffset + 16 }
              else { c with overflow := c.overflow + 2 }
  | .extended => { c with overflow := SysvX87Transport.start c.overflow + 2 }

theorem caller_legal (s : State) (p : Payload) (h : legal s) : legal (caller s p) := by
  cases p with
  | integer => exact step_legal s .int h
  | double => exact step_legal s .fp h
  | mixed => exact step_legal s .intFp h
  | extended => exact h

/-- The callee's byte offsets and overflow cursor agree with the caller's
    placement, including a mixed argument rejected by either register bank. -/
theorem cursor_simulates (s : State) (p : Payload) (h : legal s) :
    consume (cursor s) p = cursor (caller s p) := by
  have gp : s.gp ≤ 6 := h.1
  have fp : s.sse ≤ 8 := h.2
  have G : 8 * s.gp < 48 ↔ s.gp + 1 ≤ 6 := by omega
  have F : 48 + 16 * s.sse < 176 ↔ s.sse + 1 ≤ 8 := by omega
  cases p <;>
    simp [consume, cursor, caller, step, fits, registerEligible, demand, words, stackSlots,
      G, F, gp, fp, SysvX87Transport.place, SysvX87Transport.width] <;>
    split <;> simp [Nat.mul_add, Nat.add_assoc]

theorem cursor_sequence (s : State) (xs : List Payload) (h : legal s) :
    xs.foldl consume (cursor s) = cursor (xs.foldl caller s) := by
  induction xs generalizing s with
  | nil => rfl
  | cons x rest ih =>
    simp only [List.foldl_cons, cursor_simulates s x h]
    exact ih _ (caller_legal s x h)

theorem cursor_monotone (c : Cursor) (p : Payload) :
    c.gpOffset ≤ (consume c p).gpOffset ∧
    c.fpOffset ≤ (consume c p).fpOffset ∧ c.overflow ≤ (consume c p).overflow := by
  cases p <;> simp only [consume] <;> (try split) <;>
    simp only [SysvX87Transport.start] <;> omega

theorem sequence_legal (s : State) (xs : List Payload) (h : legal s) :
    legal (xs.foldl caller s) := by
  induction xs generalizing s with
  | nil => exact h
  | cons x rest ih => exact ih _ (caller_legal s x h)

/-- The exact XMM count is one admissible hidden byte. Greater upper bounds
    through eight are also valid under the calling convention. -/
def permits (used al : Nat) : Prop := used ≤ al ∧ al ≤ 8

theorem exact_count_permitted (s : State) (xs : List Payload) (h : legal s) :
    let used := (xs.foldl caller s).sse
    permits used used := ⟨Nat.le_refl _, (sequence_legal s xs h).2⟩

def payloads : List Payload := [.integer, .double, .mixed, .extended]

theorem payload_coverage (p : Payload) : p ∈ payloads := by
  cases p <;> decide

def payloadLabel : Payload → String
  | .integer => "integer"
  | .double => "double"
  | .mixed => "mixed"
  | .extended => "extended"

def pressures : List State :=
  ((List.range 6).flatMap fun i => (List.range 9).map fun f => ⟨i + 1, f, 0⟩) ++
  ((List.range 8).map fun f => ⟨0, f + 1, 0⟩) ++
  ((List.range 9).map fun f => ⟨6, f, 1⟩) ++
  ((List.range 6).map fun g => ⟨g, 8, 1⟩)

theorem pressure_coverage (s : State) (banks : legal s) (named : 0 < s.gp + s.sse)
    (stack : s.stack = 0 ∨ (s.stack = 1 ∧ (s.gp = 6 ∨ s.sse = 8))) : s ∈ pressures := by
  obtain ⟨g, f, z⟩ := s
  obtain ⟨gp, fp⟩ := banks
  simp only at gp fp named stack
  have valid : f ∈ List.range 9 := List.mem_range.mpr (by omega)
  simp only [pressures, List.mem_append]
  rcases stack with zero | ⟨one, full | full⟩
  · subst z
    by_cases unused : g = 0
    · subst g
      exact Or.inl (Or.inl (Or.inr (List.mem_map.mpr ⟨f - 1, List.mem_range.mpr (by omega), by
        congr 1
        omega⟩)))
    · exact Or.inl (Or.inl (Or.inl (List.mem_flatMap.mpr
        ⟨g - 1, List.mem_range.mpr (by omega), List.mem_map.mpr ⟨f, valid, by
          congr 1
          omega⟩⟩)))
  · subst z
    subst g
    exact Or.inl (Or.inr (List.mem_map.mpr ⟨f, valid, rfl⟩))
  · subst z
    subst f
    by_cases fullGP : g = 6
    · subst g
      exact Or.inl (Or.inr (List.mem_map.mpr ⟨8, valid, rfl⟩))
    · exact Or.inr (List.mem_map.mpr ⟨g, List.mem_range.mpr (by omega), rfl⟩)

def fixtureCount : Nat := pressures.length * payloads.length

theorem fixture_count : fixtureCount = 308 := by decide

abbrev Fixture := State × Payload

def fixtures : List Fixture := pressures.flatMap fun s => payloads.map fun p => (s, p)

/-- Preserve the promoted payload type, the increase in the XMM count,
    and each cursor update relative to va_start. Absolute cursors are
    independently checked by the full matrix. -/
def key (f : Fixture) : Payload × List Nat :=
  let (s, p) := f
  let first := caller s p
  let second := caller first .integer
  let last := caller second .double
  let origin := cursor s
  let row := fun next =>
    let c := cursor next
    [c.gpOffset - origin.gpOffset, c.fpOffset - origin.fpOffset, c.overflow - origin.overflow]
  (p, (last.sse - s.sse) :: [first, second, last].flatMap row)

def basis : List Fixture := fixtures.foldl (fun selected f =>
  if selected.any (fun rep => decide (key rep = key f)) then selected else selected ++ [f]) []

set_option maxRecDepth 4096 in
set_option maxHeartbeats 3000000 in
theorem basis_covers (f : Fixture) (member : f ∈ fixtures) : key f ∈ basis.map key := by
  have checked : fixtures.all (fun p => decide (key p ∈ basis.map key)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked f member)

theorem basis_for_pressure (s : State) (p : Payload)
    (banks : legal s) (named : 0 < s.gp + s.sse)
    (stack : s.stack = 0 ∨ (s.stack = 1 ∧ (s.gp = 6 ∨ s.sse = 8))) :
    key (s, p) ∈ basis.map key := by
  apply basis_covers
  exact List.mem_flatMap.mpr
    ⟨s, pressure_coverage s banks named stack, List.mem_map.mpr ⟨p, payload_coverage p, rfl⟩⟩

set_option maxRecDepth 4096 in
theorem basis_count : basis.length = 26 := by decide

set_option maxRecDepth 4096 in
theorem basis_minimum (selected : List Fixture)
    (covers : ∀ f ∈ fixtures, key f ∈ selected.map key) : 26 ≤ selected.length := by
  have unique : (basis.map key).Nodup := by decide
  have contained : basis.all (fun f => decide (f ∈ fixtures)) = true := by decide
  have subset : basis.map key ⊆ selected.map key := by
    intro k member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    exact covers f (of_decide_eq_true (List.all_eq_true.mp contained f hf))
  simpa only [List.length_map, basis_count] using PackIndexing.required_length _ _ unique subset

def csvRow (s : State) (p : Payload) : String :=
  let first := caller s p
  let second := caller first .integer
  let last := caller second .double
  let row := fun next =>
    let c := cursor next
    [toString c.gpOffset, toString c.fpOffset, toString (8 * (c.overflow - s.stack))]
  String.intercalate "," ([toString s.gp, toString s.sse, toString s.stack,
    payloadLabel p, toString last.sse] ++ [s, first, second, last].flatMap row)

end AbiLean.SysvVariadicCursor
