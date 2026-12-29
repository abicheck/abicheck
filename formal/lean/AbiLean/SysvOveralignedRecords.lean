import AbiLean.SysvVectorStack

/- Two fixed-extent 64-byte scalar records with explicit alignments of 16,
   32, or 64 bytes. The records are always passed in memory. -/
namespace AbiLean.SysvOveralignedRecords
open SysvCallAllocation
open SysvVectorStack (Width Frame lanes align align_shift relative widths)

def put (f : Frame) (w : Width) : List Slot × Frame :=
  let start := align w f.args.stack
  ((List.range 8).map fun i => .stack (start + i),
    ⟨{ f.args with stack := start + 8 }, max f.alignment (lanes w)⟩)

theorem aligned_record (f : Frame) (w : Width) :
    align w f.args.stack % lanes w = 0 ∧
    (put f w).2.args.stack = align w f.args.stack + 8 :=
  ⟨(SysvVectorStack.aligned_slot w f.args.stack).2.1, rfl⟩

theorem put_shift (f : Frame) (w : Width) (blocks : Nat) :
    put (f.shift (8 * blocks)) w =
      ((put f w).1.map (Slot.shift (8 * blocks)), (put f w).2.shift (8 * blocks)) := by
  simp [put, Frame.shift, State.shift, align_shift, List.map_map, Function.comp_def,
    Slot.shift, Nat.add_assoc]

structure Fixture where
  stack : Nat
  first : Width
  second : Width
  deriving DecidableEq

def fixtures : List Fixture :=
  (List.range 8).flatMap fun stack =>
    widths.flatMap fun first => widths.map fun second => ⟨stack, first, second⟩

theorem fixture_coverage (f : Fixture) (phase : f.stack < 8) : f ∈ fixtures := by
  have width_mem (w : Width) : w ∈ widths := by cases w <;> decide
  exact List.mem_flatMap.mpr ⟨f.stack, List.mem_range.mpr phase, List.mem_flatMap.mpr
    ⟨f.first, width_mem f.first, List.mem_map.mpr ⟨f.second, width_mem f.second, by cases f; rfl⟩⟩⟩

theorem fixture_count : fixtures.length = 72 := by decide

def trace (f : Fixture) : List (List Slot) × Frame :=
  let (first, afterFirst) := put ⟨⟨6, 0, f.stack⟩, 2⟩ f.first
  let (second, afterSecond) := put afterFirst f.second
  let (tail, after) := SysvCallAllocation.allocate afterSecond.args [.int, .fp]
  (first :: second :: tail, { afterSecond with args := after })

/-- A memory result reserves one GP register, leaving five explicit integer
    parameters. An ordinary result leaves six. Both reach this same state. -/
def entry (hiddenResult : Bool) (stack : Nat) : Frame :=
  ⟨⟨(if hiddenResult then 1 else 0) + (if hiddenResult then 5 else 6), 0, stack⟩, 2⟩

theorem entry_eq (hiddenResult : Bool) (stack : Nat) :
    entry hiddenResult stack = ⟨⟨6, 0, stack⟩, 2⟩ := by cases hiddenResult <;> rfl

def key (f : Fixture) : Width × Width × Nat × List (List Slot) :=
  let (slots, frame) := trace f
  (f.first, f.second, frame.alignment, slots.map (List.map (relative f.stack)))

private theorem relative_shift (start delta : Nat) (slot : Slot) :
    relative (delta + start) (slot.shift delta) = relative start slot := by
  cases slot <;> simp [relative, Slot.shift] <;> omega

theorem trace_shift (f : Fixture) (blocks : Nat) :
    trace { f with stack := 8 * blocks + f.stack } =
      ((trace f).1.map (List.map (Slot.shift (8 * blocks))),
       (trace f).2.shift (8 * blocks)) := by
  unfold trace
  change (let (first, afterFirst) := put ((⟨⟨6, 0, f.stack⟩, 2⟩ : Frame).shift (8 * blocks)) f.first
    let (second, afterSecond) := put afterFirst f.second
    let (tail, after) := SysvCallAllocation.allocate afterSecond.args [.int, .fp]
    (first :: second :: tail, { afterSecond with args := after })) = _
  rw [put_shift]
  simp only []
  rw [put_shift]
  simp [Frame.shift, SysvCallAllocation.allocate_shift]

theorem key_shift (f : Fixture) (blocks : Nat) :
    key { f with stack := 8 * blocks + f.stack } = key f := by
  cases saved : trace f with
  | mk slots after =>
    simp [key, trace_shift, saved, Frame.shift, List.map_map, Function.comp_def, relative_shift]

def period (f : Fixture) : Nat := max (lanes f.first) (lanes f.second)
def normalize (f : Fixture) : Fixture := { f with stack := f.stack % period f }
def basis : List Fixture := fixtures.filter fun f => f.stack < period f

private theorem period_bounds (f : Fixture) : 0 < period f ∧ period f ≤ 8 := by
  cases f with
  | mk _ first second => cases first <;> cases second <;> simp [period, lanes] <;> decide

theorem basis_covers (f : Fixture) (member : f ∈ fixtures) : key f ∈ basis.map key := by
  have checked : fixtures.all (fun p => decide (key (normalize p) = key p)) = true := by decide
  have phase := Nat.mod_lt f.stack (period_bounds f).1
  have representative := fixture_coverage (normalize f) (Nat.lt_of_lt_of_le phase (period_bounds f).2)
  exact List.mem_map.mpr ⟨normalize f, List.mem_filter.mpr ⟨representative, by
    simpa [normalize] using phase⟩, of_decide_eq_true (List.all_eq_true.mp checked f member)⟩

theorem basis_for_cursor (f : Fixture) : key f ∈ basis.map key := by
  let phase := { f with stack := f.stack % 8 }
  have original : { phase with stack := 8 * (f.stack / 8) + phase.stack } = f := by
    cases f
    simp [phase]
    omega
  have same : key f = key phase :=
    (congrArg key original.symm).trans (key_shift phase (f.stack / 8))
  rw [same]
  exact basis_covers phase (fixture_coverage _ (Nat.mod_lt _ (by decide)))

theorem basis_count : basis.length = 54 := by decide

theorem basis_minimum (selected : List Fixture)
    (covers : ∀ f ∈ fixtures, key f ∈ selected.map key) : 54 ≤ selected.length := by
  have unique : (basis.map key).Nodup := by decide
  have subset : basis.map key ⊆ selected.map key := by
    intro k member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    exact covers f (List.mem_filter.mp hf).1
  simpa only [List.length_map, basis_count] using PackIndexing.required_length _ _ unique subset

def row (f : Fixture) : String :=
  let (slots, after) := trace f
  String.intercalate "," ([toString f.stack, toString (8 * lanes f.first),
    toString (8 * lanes f.second), toString (8 * after.alignment)] ++
    slots.map fun group => String.intercalate "+" (group.map slotLabel))

end AbiLean.SysvOveralignedRecords
