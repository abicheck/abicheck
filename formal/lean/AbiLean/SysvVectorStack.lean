import AbiLean.SysvCallAllocation
import AbiLean.SysvX87Transport

namespace AbiLean.SysvVectorStack
open SysvCallAllocation

inductive Width | v16 | v32 | v64
  deriving DecidableEq

def lanes : Width → Nat
  | .v16 => 2
  | .v32 => 4
  | .v64 => 8

def align (w : Width) (stack : Nat) : Nat :=
  (stack + lanes w - 1) / lanes w * lanes w

structure Frame where
  args : State
  alignment : Nat

inductive Input
  | scalar (arg : Arg)
  | vector (width : Width)

/-- A full-width vector uses one SSE register index. Its SSEUP lanes do
    not occupy further indices. A spill aligns the whole vector slot. -/
def put (f : Frame) : Input → List Slot × Frame
  | .scalar arg =>
    let (slots, after) := step f.args arg
    (slots, { f with args := after })
  | .vector w =>
    if f.args.sse < 8 then
      ([.sse f.args.sse], { f with args := { f.args with sse := f.args.sse + 1 } })
    else
      let start := align w f.args.stack
      ((List.range (lanes w)).map fun i => .stack (start + i),
        ⟨{ f.args with stack := start + lanes w }, max f.alignment (lanes w)⟩)

def allocate (f : Frame) : List Input → List (List Slot) × Frame
  | [] => ([], f)
  | x :: rest =>
    let (slots, next) := put f x
    let (tail, last) := allocate next rest
    (slots :: tail, last)

def Frame.shift (f : Frame) (delta : Nat) : Frame :=
  { f with args := f.args.shift delta }

theorem aligned_slot (w : Width) (stack : Nat) :
    stack ≤ align w stack ∧ align w stack % lanes w = 0 ∧ align w stack < stack + lanes w := by
  cases w <;> simp [align, lanes] <;> omega

theorem align_shift (w : Width) (stack blocks : Nat) :
    align w (8 * blocks + stack) = 8 * blocks + align w stack := by
  cases w <;> simp [align, lanes] <;> omega

theorem put_shift (f : Frame) (x : Input) (blocks : Nat) :
    put (f.shift (8 * blocks)) x =
      ((put f x).1.map (Slot.shift (8 * blocks)), (put f x).2.shift (8 * blocks)) := by
  cases x with
  | scalar a => simp [put, Frame.shift, step_shift]
  | vector w =>
    have h : (f.shift (8 * blocks)).args.sse = f.args.sse := rfl
    simp only [put, h]
    split
    · rfl
    · simp [Frame.shift, State.shift, align_shift, List.map_map, Function.comp_def, Slot.shift,
        Nat.add_assoc]

theorem allocate_shift (f : Frame) (xs : List Input) (blocks : Nat) :
    allocate (f.shift (8 * blocks)) xs =
      ((allocate f xs).1.map (List.map (Slot.shift (8 * blocks))),
       (allocate f xs).2.shift (8 * blocks)) := by
  induction xs generalizing f with
  | nil => rfl
  | cons a rest ih => simp [allocate, put_shift, ih]

inductive MixedInput
  | packed (input : Input)
  | extended (shape : SysvX87Transport.Shape)

def putMixed (f : Frame) : MixedInput → List Slot × Frame
  | .packed input => put f input
  | .extended shape =>
    let (slots, after) := SysvX87Transport.place f.args shape
    (slots, ⟨after, max f.alignment 2⟩)

def allocateMixed (f : Frame) : List MixedInput → List (List Slot) × Frame
  | [] => ([], f)
  | input :: tail =>
    let (slots, next) := putMixed f input
    let (rest, after) := allocateMixed next tail
    (slots :: rest, after)

theorem putMixed_shift (f : Frame) (input : MixedInput) (blocks : Nat) :
    putMixed (f.shift (8 * blocks)) input =
      ((putMixed f input).1.map (Slot.shift (8 * blocks)),
       (putMixed f input).2.shift (8 * blocks)) := by
  cases input with
  | packed arg => exact put_shift f arg blocks
  | extended shape =>
    have equal : 2 * (4 * blocks) = 8 * blocks := by omega
    have placed := SysvX87Transport.place_even_translation f.args shape (4 * blocks)
    rw [equal] at placed
    simp [putMixed, Frame.shift, placed]

theorem allocateMixed_shift (f : Frame) (inputs : List MixedInput) (blocks : Nat) :
    allocateMixed (f.shift (8 * blocks)) inputs =
      ((allocateMixed f inputs).1.map (List.map (Slot.shift (8 * blocks))),
       (allocateMixed f inputs).2.shift (8 * blocks)) := by
  induction inputs generalizing f with
  | nil => rfl
  | cons input tail ih => simp [allocateMixed, putMixed_shift, ih]

/-- Arbitrary cursors and finite input sequences need only eight stack
    phases, including when a long double changes the next vector spill. -/
theorem allocateMixed_phase (f : Frame) (inputs : List MixedInput) :
    let origin := { f with args := { f.args with stack := f.args.stack % 8 } }
    let delta := 8 * (f.args.stack / 8)
    allocateMixed f inputs =
      ((allocateMixed origin inputs).1.map (List.map (Slot.shift delta)),
       (allocateMixed origin inputs).2.shift delta) := by
  dsimp only
  have restored :
      ({ f with args := { f.args with stack := f.args.stack % 8 } } : Frame).shift
        (8 * (f.args.stack / 8)) = f := by
    cases f with
    | mk s alignment =>
      cases s
      simp [Frame.shift, State.shift]
      omega
  simpa only [restored] using
    allocateMixed_shift { f with args := { f.args with stack := f.args.stack % 8 } }
      inputs (f.args.stack / 8)

/-- A spilled ZMM argument distinguishes all eight cursor phases by its
    relative padding. Thus a normalized table preserving exact placement
    across this mixed fragment cannot merge any of those phases. -/
theorem spill_padding_distinguishes_phases (left right : Nat)
    (l : left < 8) (r : right < 8)
    (same : align .v64 left - left = align .v64 right - right) : left = right := by
  simp only [align, lanes] at same
  omega

def x87ResultFrame (shape : SysvX87Transport.Shape) : Frame :=
  ⟨⟨SysvX87Transport.hidden (SysvX87Transport.result shape), 0, 0⟩, 2⟩

/-- A tagged MEMORY result advances the INTEGER bank once. A scalar or
    complex x87 result has no effect on the vector or argument banks. -/
theorem mixed_x87_result_prefix (shape : SysvX87Transport.Shape) :
    x87ResultFrame shape =
      if SysvX87Transport.result shape = .indirect then
        (putMixed ⟨⟨0, 0, 0⟩, 2⟩ (.packed (.scalar .int))).2
      else ⟨⟨0, 0, 0⟩, 2⟩ := by
  cases shape <;> rfl

theorem register_vector_keeps_alignment (f : Frame) (w : Width) (free : f.args.sse < 8) :
    (put f (.vector w)).2.alignment = f.alignment := by simp [put, free]

theorem spill_requires_vector_alignment (f : Frame) (w : Width) (full : 8 ≤ f.args.sse) :
    lanes w ≤ (put f (.vector w)).2.alignment := by
  simpa [put, Nat.not_lt_of_ge full] using Nat.le_max_right f.alignment (lanes w)

structure Fixture where
  sse : Nat
  stack : Nat
  first : Width
  second : Width
  deriving DecidableEq

def widths : List Width := [.v16, .v32, .v64]
def fixtures : List Fixture :=
  [6, 7, 8].flatMap fun sse => (List.range 8).flatMap fun stack =>
    widths.flatMap fun first => widths.map fun second => ⟨sse, stack, first, second⟩

theorem fixture_coverage (f : Fixture) (sse : f.sse ∈ [6, 7, 8]) (phase : f.stack < 8) :
    f ∈ fixtures := by
  have width_mem (w : Width) : w ∈ widths := by cases w <;> decide
  exact List.mem_flatMap.mpr ⟨f.sse, sse, List.mem_flatMap.mpr
    ⟨f.stack, List.mem_range.mpr phase, List.mem_flatMap.mpr
      ⟨f.first, width_mem f.first, List.mem_map.mpr ⟨f.second, width_mem f.second, by cases f; rfl⟩⟩⟩⟩

set_option maxRecDepth 4096 in
theorem fixture_count : fixtures.length = 216 := by decide

def trace (f : Fixture) : List (List Slot) × Frame :=
  allocate ⟨⟨6, f.sse, f.stack⟩, 2⟩
    [.vector f.first, .vector f.second, .scalar .int, .scalar .fp]

def relative (stack : Nat) : Slot → Slot
  | .stack n => .stack (n - stack)
  | slot => slot

def key (f : Fixture) : Width × Width × Nat × List (List Slot) :=
  let (slots, frame) := trace f
  (f.first, f.second, frame.alignment, slots.map (List.map (relative f.stack)))

private theorem relative_shift (start delta : Nat) (slot : Slot) :
    relative (delta + start) (slot.shift delta) = relative start slot := by
  cases slot <;> simp [relative, Slot.shift] <;> omega

theorem trace_shift (f : Fixture) (blocks : Nat) :
    trace { f with stack := 8 * blocks + f.stack } =
      ((trace f).1.map (List.map (Slot.shift (8 * blocks))),
       (trace f).2.shift (8 * blocks)) :=
  allocate_shift ⟨⟨6, f.sse, f.stack⟩, 2⟩
    [.vector f.first, .vector f.second, .scalar .int, .scalar .fp] blocks

theorem key_shift (f : Fixture) (blocks : Nat) :
    key { f with stack := 8 * blocks + f.stack } = key f := by
  cases saved : trace f with
  | mk slots after =>
    simp [key, trace_shift, saved, Frame.shift, List.map_map, Function.comp_def, relative_shift]

/-- The largest spilled vector determines the stack phase that can affect
    the relative trace. With both vectors in registers no phase is needed. -/
def period (f : Fixture) : Nat :=
  if f.sse < 7 then 1 else if f.sse = 7 then lanes f.second
  else max (lanes f.first) (lanes f.second)

theorem period_bounds (f : Fixture) : 0 < period f ∧ period f ≤ 8 := by
  unfold period
  split
  · decide
  · split <;> cases f.first <;> cases f.second <;> decide

def normalize (f : Fixture) : Fixture := { f with stack := f.stack % period f }

def basis : List Fixture := fixtures.filter fun f => f.stack < period f

set_option maxRecDepth 4096 in
theorem basis_covers (f : Fixture) (member : f ∈ fixtures) : key f ∈ basis.map key := by
  have checked : fixtures.all (fun p => decide (key (normalize p) = key p)) = true := by decide
  have same := of_decide_eq_true (List.all_eq_true.mp checked f member)
  have checkedSse : fixtures.all (fun p => decide (p.sse ∈ [6, 7, 8])) = true := by decide
  have sse := of_decide_eq_true (List.all_eq_true.mp checkedSse f member)
  have phase := Nat.mod_lt f.stack (period_bounds f).1
  have representative : normalize f ∈ fixtures :=
    fixture_coverage _ sse (Nat.lt_of_lt_of_le phase (period_bounds f).2)
  exact List.mem_map.mpr ⟨normalize f, List.mem_filter.mpr ⟨representative, by
    simpa [normalize, period] using phase⟩, same⟩

/-- A prior scalar spill count can be arbitrarily large. The same finite
    basis covers all relative observations at the admitted SSE pressures. -/
theorem basis_for_cursor (f : Fixture) (sse : f.sse ∈ [6, 7, 8]) : key f ∈ basis.map key := by
  let phase := { f with stack := f.stack % 8 }
  have original : { phase with stack := 8 * (f.stack / 8) + phase.stack } = f := by
    cases f
    simp [phase]
    omega
  have representative : phase ∈ fixtures := fixture_coverage _ sse (Nat.mod_lt _ (by decide))
  have same : key f = key phase :=
    (congrArg key original.symm).trans (key_shift phase (f.stack / 8))
  rw [same]
  exact basis_covers phase representative

set_option maxRecDepth 4096 in
theorem basis_count : basis.length = 105 := by decide

set_option maxHeartbeats 8000000 in
set_option maxRecDepth 4096 in
theorem basis_minimum (selected : List Fixture)
    (covers : ∀ f ∈ fixtures, key f ∈ selected.map key) : 105 ≤ selected.length := by
  have unique : (basis.map key).Nodup := by decide
  have subset : basis.map key ⊆ selected.map key := by
    intro k member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    exact covers f (List.mem_filter.mp hf).1
  simpa only [List.length_map, basis_count] using PackIndexing.required_length _ _ unique subset

def row (f : Fixture) : String :=
  let (slots, after) := trace f
  String.intercalate "," ([toString f.sse, toString f.stack, toString (8 * lanes f.first),
    toString (8 * lanes f.second), toString (8 * after.alignment)] ++
    slots.map fun group => String.intercalate "+" (group.map slotLabel))

def mixedRow (f : Fixture) : String :=
  let (slots, after) := allocateMixed ⟨⟨6, f.sse, f.stack⟩, 2⟩
    [.packed (.vector f.first), .extended .scalar, .packed (.vector f.second),
      .packed (.scalar .int), .packed (.scalar .fp)]
  String.intercalate "," ([toString f.sse, toString f.stack, toString (8 * lanes f.first),
    toString (8 * lanes f.second), toString (8 * after.alignment)] ++
    slots.map fun group => String.intercalate "+" (group.map slotLabel))

end AbiLean.SysvVectorStack
