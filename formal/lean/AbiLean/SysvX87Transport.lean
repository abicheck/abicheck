import AbiLean.SysvCallAllocation

namespace AbiLean.SysvX87Transport
open SysvCallAllocation

/-- Default SysV LP64 extended precision. A tagged record has a byte tag
    before its naturally aligned long double. -/
inductive Shape
  | scalar | singleton | complex | tagged
  deriving DecidableEq

inductive Return
  | st0 | st0st1 | indirect
  deriving DecidableEq

def result : Shape → Return
  | .scalar | .singleton => .st0
  | .complex => .st0st1
  | .tagged => .indirect

def width : Shape → Nat
  | .scalar | .singleton => 2
  | .complex | .tagged => 4

def hidden : Return → Nat
  | .indirect => 1
  | _ => 0

/-- An x87-class input uses memory even with both register banks free.
    The first stack argument word uses a 16-byte-aligned base. -/
def start (cursor : Nat) : Nat := cursor + cursor % 2

def place (s : State) (shape : Shape) : List Slot × State :=
  let base := start s.stack
  ((List.range (width shape)).map fun i => .stack (base + i),
    { s with stack := base + width shape })

theorem stack_alignment (cursor : Nat) :
    cursor ≤ start cursor ∧ (start cursor) % 2 = 0 ∧ start cursor ≤ cursor + 1 := by
  unfold start
  omega

theorem unchanged_banks (s : State) (shape : Shape) :
    (place s shape).2.gp = s.gp ∧ (place s shape).2.sse = s.sse := by
  exact ⟨rfl, rfl⟩

theorem place_even_translation (s : State) (shape : Shape) (blocks : Nat) :
    place (s.shift (2 * blocks)) shape =
      ((place s shape).1.map (Slot.shift (2 * blocks)), (place s shape).2.shift (2 * blocks)) := by
  have aligned : start (2 * blocks + s.stack) = 2 * blocks + start s.stack := by
    unfold start
    omega
  simp [place, State.shift, aligned, List.map_map, Function.comp_def, Slot.shift, Nat.add_assoc]

inductive Input
  | ordinary (arg : Arg)
  | wide (shape : Shape)

def inputStep (s : State) : Input → List Slot × State
  | .ordinary arg => step s arg
  | .wide shape => place s shape

def allocateInputs (s : State) : List Input → List (List Slot) × State
  | [] => ([], s)
  | input :: tail =>
    let (positions, after) := inputStep s input
    let (rest, final) := allocateInputs after tail
    (positions :: rest, final)

theorem mixed_even_translation (s : State) (arguments : List Input) (blocks : Nat) :
    allocateInputs (s.shift (2 * blocks)) arguments =
      ((allocateInputs s arguments).1.map (List.map (Slot.shift (2 * blocks))),
       (allocateInputs s arguments).2.shift (2 * blocks)) := by
  induction arguments generalizing s with
  | nil => rfl
  | cons input tail ih =>
    cases input <;> simp [allocateInputs, inputStep, step_shift, place_even_translation, ih]

theorem one_word_is_not_a_translation (shape : Shape) :
    (place ⟨0, 0, 1⟩ shape).2.stack ≠ ((place ⟨0, 0, 0⟩ shape).2.shift 1).stack := by
  simp [place, State.shift, start]

def shapes : List Shape := [.scalar, .singleton, .complex, .tagged]

def Fixture := Shape × Bool

def fixtures : List Fixture :=
  shapes.flatMap fun shape => [(shape, false), (shape, true)]

structure Trace where
  returned : Return
  headSlots : List Slot
  wideSlots : List Slot
  tailSlots : List Slot
  cursor : Nat
  deriving DecidableEq

/-- Return location and every input coordinate at the representative cursor. -/
def key (f : Fixture) : Trace :=
  let incoming := ⟨hidden (result f.1), 0, 0⟩
  let (head, state) := allocate incoming (List.replicate (6 - incoming.gp + f.2.toNat) .int)
  let (wide, after) := place state f.1
  let (tail, final) := allocate after [.int, .fp]
  ⟨result f.1, head.flatten, wide, tail.flatten, final.stack⟩

def basis : List Fixture := fixtures.filter fun f => f.1 != .singleton

theorem parity_table_complete (shape : Shape) (cursor : Nat) :
    (shape, cursor % 2 == 1) ∈ fixtures ∧
    cursor = 2 * (cursor / 2) + (cursor % 2 == 1).toNat := by
  constructor
  · cases shape <;> cases (cursor % 2 == 1) <;> decide
  · have parity : cursor % 2 = 0 ∨ cursor % 2 = 1 := by omega
    rcases parity with even | odd
    · simp [even]; omega
    · simp [odd]; omega

theorem basis_covers (f : Fixture) (member : f ∈ fixtures) : key f ∈ basis.map key := by
  have checked : fixtures.all (fun p => decide (key p ∈ basis.map key)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked f member)

theorem basis_count : basis.length = 6 := by decide

theorem basis_minimum (selected : List Fixture)
    (covers : ∀ f ∈ fixtures, key f ∈ selected.map key) : 6 ≤ selected.length := by
  have unique : (basis.map key).Nodup := by decide
  have subset : basis.map key ⊆ selected.map key := by
    intro route member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    exact covers f (List.mem_filter.mp hf).1
  simpa only [List.length_map, basis_count] using PackIndexing.required_length _ _ unique subset

def shapeLabel : Shape → String
  | .scalar => "scalar"
  | .singleton => "singleton"
  | .complex => "complex"
  | .tagged => "tagged"

def resultLabel : Return → String
  | .st0 => "st0"
  | .st0st1 => "st0+st1"
  | .indirect => "rdi->rax"

def csvRow (f : Fixture) : String :=
  let trace := key f
  let slots := fun xs => String.intercalate "+" (xs.map slotLabel)
  String.intercalate "," [shapeLabel f.1, toString f.2.toNat, resultLabel trace.returned,
    slots trace.headSlots, slots trace.wideSlots, slots trace.tailSlots]

end AbiLean.SysvX87Transport
