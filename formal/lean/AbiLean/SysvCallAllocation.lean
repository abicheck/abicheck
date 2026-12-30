import AbiLean.PackIndexing

/- Ordinary named arguments after SysV AMD64 classification. Each data
   word occupies one eightbyte. Stack objects in this fragment require no
   alignment beyond eight bytes. Vector lanes, x87, variadic metadata and
   classification of source types are separate obligations. -/
namespace AbiLean.SysvCallAllocation

structure State where
  gp : Nat
  sse : Nat
  stack : Nat
  deriving DecidableEq

inductive Word
  | int | fp
  deriving DecidableEq

inductive Arg
  | int | fp | intInt | intFp | fpInt | fpFp
  | memory (slots : Nat)
  | classified (slots : Nat) (payload : List Word)
  deriving DecidableEq

inductive Slot
  | gp : Nat → Slot
  | sse : Nat → Slot
  | stack : Nat → Slot
  deriving DecidableEq

def words : Arg → List Word
  | .int => [.int]
  | .fp => [.fp]
  | .intInt => [.int, .int]
  | .intFp => [.int, .fp]
  | .fpInt => [.fp, .int]
  | .fpFp => [.fp, .fp]
  | .memory _ => []
  | .classified _ payload => payload

def stackSlots (arg : Arg) : Nat :=
  match arg with
  | .memory slots | .classified slots _ => slots
  | _ => (words arg).length

def registerEligible : Arg → Bool
  | .memory _ => false
  | _ => true

def registers (s : State) : List Word → List Slot
  | [] => []
  | .int :: rest => .gp s.gp :: registers { s with gp := s.gp + 1 } rest
  | .fp :: rest => .sse s.sse :: registers { s with sse := s.sse + 1 } rest

def demand (arg : Arg) : Nat × Nat :=
  ((words arg).countP (· == .int), (words arg).countP (· == .fp))

def fits (s : State) (arg : Arg) : Bool :=
  registerEligible arg && decide (s.gp + (demand arg).1 ≤ 6 ∧ s.sse + (demand arg).2 ≤ 8)

def step (s : State) (arg : Arg) : List Slot × State :=
  if fits s arg then
    (registers s (words arg), ⟨s.gp + (demand arg).1, s.sse + (demand arg).2, s.stack⟩)
  else
    let count := stackSlots arg
    ((List.range count).map fun i => .stack (s.stack + i), { s with stack := s.stack + count })

def legal (s : State) : Prop := s.gp ≤ 6 ∧ s.sse ≤ 8

theorem step_legal (s : State) (arg : Arg) (bounded : legal s) : legal (step s arg).2 := by
  unfold step
  split
  · rename_i allocated
    simpa only [legal, fits, Bool.and_eq_true, decide_eq_true_eq] using (Bool.and_eq_true_iff.mp allocated).2
  · exact bounded

/-- Rejection spends stack slots and commits neither tentative register bank. -/
theorem rollback (s : State) (arg : Arg) (blocked : fits s arg = false) :
    (step s arg).2.gp = s.gp ∧ (step s arg).2.sse = s.sse := by
  simp [step, blocked]

def allocate (s : State) : List Arg → List (List Slot) × State
  | [] => ([], s)
  | arg :: rest =>
    let (used, next) := step s arg
    let (tail, final) := allocate next rest
    (used :: tail, final)

theorem allocate_legal (s : State) (args : List Arg) (bounded : legal s) :
    legal (allocate s args).2 := by
  induction args generalizing s with
  | nil => exact bounded
  | cons arg rest ih => exact ih (step s arg).2 (step_legal s arg bounded)

theorem allocate_append (s : State) (head suffix : List Arg) :
    allocate s (head ++ suffix) =
      ((allocate s head).1 ++ (allocate (allocate s head).2 suffix).1,
       (allocate (allocate s head).2 suffix).2) := by
  induction head generalizing s with
  | nil => rfl
  | cons arg rest ih => simp [allocate, ih]

/-- Two prefixes that leave the same ABI state have the same suffix for
    every finite continuation, without a bound on length or spill count. -/
theorem same_continuation (a b : State) (left right suffix : List Arg)
    (same : (allocate a left).2 = (allocate b right).2) :
    allocate (allocate a left).2 suffix = allocate (allocate b right).2 suffix := by
  rw [same]

def State.shift (s : State) (delta : Nat) : State := { s with stack := delta + s.stack }

def Slot.shift (delta : Nat) : Slot → Slot
  | .stack i => .stack (delta + i)
  | slot => slot

private theorem registers_shift (s : State) (delta : Nat) (xs : List Word) :
    registers (s.shift delta) xs = (registers s xs).map (Slot.shift delta) := by
  induction xs generalizing s with
  | nil => rfl
  | cons word rest ih =>
    cases word with
    | int =>
      simp only [registers, List.map_cons, Slot.shift, List.cons.injEq, true_and]
      exact ⟨rfl, ih { s with gp := s.gp + 1 }⟩
    | fp =>
      simp only [registers, List.map_cons, Slot.shift, List.cons.injEq, true_and]
      exact ⟨rfl, ih { s with sse := s.sse + 1 }⟩

/-- The register state is finite. Every nonzero stack cursor translates the
    zero-cursor transition without changing the register decisions. -/
theorem step_shift (s : State) (delta : Nat) (arg : Arg) :
    step (s.shift delta) arg = ((step s arg).1.map (Slot.shift delta), (step s arg).2.shift delta) := by
  have hf : fits (s.shift delta) arg = fits s arg := rfl
  simp only [step, hf]
  split
  · rw [registers_shift]
    rfl
  · simp [State.shift, Slot.shift, List.map_map, Function.comp_def, Nat.add_assoc]

theorem allocate_shift (s : State) (delta : Nat) (args : List Arg) :
    allocate (s.shift delta) args =
      ((allocate s args).1.map (List.map (Slot.shift delta)), (allocate s args).2.shift delta) := by
  induction args generalizing s with
  | nil => rfl
  | cons arg rest ih => simp [allocate, step_shift, ih]

def probe (s : State) : List Slot × List Slot × List Slot :=
  ((step s .int).1, (step s .fp).1, (step s (.memory 3)).1)

theorem int_slot (s : State) : (step s .int).1 =
    [if s.gp < 6 then .gp s.gp else .stack s.stack] ∨ 8 < s.sse := by
  by_cases f : s.sse ≤ 8
  · left
    by_cases g : s.gp < 6
    · simp [step, fits, registerEligible, demand, words, registers, f, g, show s.gp + 1 ≤ 6 by omega]
    · simp [step, fits, registerEligible, demand, words, stackSlots, registers, f, g, List.range_succ,
        show ¬ s.gp + 1 ≤ 6 by omega]
  · right; omega

theorem fp_slot (s : State) : (step s .fp).1 =
    [if s.sse < 8 then .sse s.sse else .stack s.stack] ∨ 6 < s.gp := by
  by_cases g : s.gp ≤ 6
  · left
    by_cases f : s.sse < 8
    · simp [step, fits, registerEligible, demand, words, registers, g, f, show s.sse + 1 ≤ 8 by omega]
    · simp [step, fits, registerEligible, demand, words, stackSlots, registers, g, f, List.range_succ,
        show ¬ s.sse + 1 ≤ 8 by omega]
  · right; omega

private theorem memory_first (s : State) : (step s (.memory 3)).1.head? = some (.stack s.stack) := by
  simp [step, fits, registerEligible, stackSlots, List.range_succ]

/-- Three singleton continuations recover the full legal state. In particular,
    forgetting stack position can silently merge observably different prefixes. -/
theorem probe_injective (s t : State) (hs : legal s) (ht : legal t)
    (same : probe s = probe t) : s = t := by
  have stackEq : s.stack = t.stack := by
    have h := congrArg (fun v => v.2.2.head?) same
    simp only [probe, memory_first, Option.some.injEq, Slot.stack.injEq] at h
    exact h
  have gpEq : s.gp = t.gp := by
    have h := congrArg Prod.fst same
    have a := (int_slot s).resolve_right (Nat.not_lt_of_le hs.2)
    have b := (int_slot t).resolve_right (Nat.not_lt_of_le ht.2)
    simp only [probe, a, b, List.cons.injEq, and_true] at h
    by_cases g₁ : s.gp < 6 <;> by_cases g₂ : t.gp < 6 <;> simp_all [legal] <;> omega
  have sseEq : s.sse = t.sse := by
    have h := congrArg (fun v => v.2.1) same
    have a := (fp_slot s).resolve_right (Nat.not_lt_of_le hs.1)
    have b := (fp_slot t).resolve_right (Nat.not_lt_of_le ht.1)
    simp only [probe, a, b, List.cons.injEq, and_true] at h
    by_cases f₁ : s.sse < 8 <;> by_cases f₂ : t.sse < 8 <;> simp_all [legal] <;> omega
  cases s; cases t; simp_all

def pressures : List State := (List.range 7).flatMap fun gp =>
  (List.range 9).map fun sse => ⟨gp, sse, 0⟩

theorem pressure_count : pressures.length = 63 := by decide

theorem pressure_complete (s : State) (h : legal s) (zero : s.stack = 0) : s ∈ pressures := by
  exact List.mem_flatMap.mpr ⟨s.gp, List.mem_range.mpr (by have := h.1; omega),
    List.mem_map.mpr ⟨s.sse, List.mem_range.mpr (by have := h.2; omega), by cases s; simp_all⟩⟩

def reachingPrefix (s : State) : List Arg := List.replicate s.gp .int ++ List.replicate s.sse .fp

theorem pressures_reachable (s : State) (h : legal s) (zero : s.stack = 0) :
    (allocate ⟨0, 0, 0⟩ (reachingPrefix s)).2 = s := by
  have checked : pressures.all (fun p => decide ((allocate ⟨0, 0, 0⟩ (reachingPrefix p)).2 = p)) = true := by
    decide +kernel
  exact of_decide_eq_true (List.all_eq_true.mp checked s (pressure_complete s h zero))

theorem pressure_minimum (selected : List State)
    (covers : pressures.map probe ⊆ selected.map probe) : 63 ≤ selected.length := by
  have unique : (pressures.map probe).Nodup := by decide +kernel
  simpa only [List.length_map, pressure_count] using
    PackIndexing.required_length _ _ unique covers

def args : List Arg := [.int, .fp, .intInt, .intFp, .fpInt, .fpFp, .memory 3]

def transitions : List (State × Arg) := pressures.flatMap fun s => args.map (s, ·)

set_option maxRecDepth 2048 in
theorem transition_count : transitions.length = 441 := by decide +kernel

theorem transition_complete (s : State) (arg : Arg) (member : arg ∈ args)
    (h : legal s) (zero : s.stack = 0) :
    (s, arg) ∈ transitions := by
  exact List.mem_flatMap.mpr ⟨s, pressure_complete s h zero, List.mem_map.mpr ⟨arg, member, rfl⟩⟩

theorem transition_in_domain (t : State × Arg) (member : t ∈ transitions) :
    legal t.1 ∧ t.1.stack = 0 := by
  obtain ⟨s, stateMem, tail⟩ := List.mem_flatMap.mp member
  obtain ⟨arg, _, rfl⟩ := List.mem_map.mp tail
  obtain ⟨gp, gpMem, fp⟩ := List.mem_flatMap.mp stateMem
  obtain ⟨sse, sseMem, rfl⟩ := List.mem_map.mp fp
  exact ⟨⟨Nat.le_of_lt_succ (List.mem_range.mp gpMem),
    Nat.le_of_lt_succ (List.mem_range.mp sseMem)⟩, rfl⟩

def State.origin (s : State) : State := { s with stack := 0 }

/-- A transition at any stack cursor is represented by a certified row. -/
theorem normalize_transition (s : State) (arg : Arg) (member : arg ∈ args) (h : legal s) :
    (s.origin, arg) ∈ transitions ∧
    step s arg = ((step s.origin arg).1.map (Slot.shift s.stack),
                  (step s.origin arg).2.shift s.stack) := by
  have restored : s.origin.shift s.stack = s := by cases s; simp [State.origin, State.shift]
  refine ⟨transition_complete s.origin arg member h rfl, ?_⟩
  simpa only [restored] using step_shift s.origin s.stack arg

def transitionTable : List ((State × Arg) × (List Slot × State)) :=
  transitions.map fun key => (key, step key.1 key.2)

theorem transitionTable_count : transitionTable.length = 441 := by
  simp [transitionTable, transition_count]

def tableStep (s : State) (arg : Arg) : Option (List Slot × State) :=
  (transitionTable.find? fun row => decide (row.1 = (s.origin, arg))).map
    fun (_, slots, next) => (slots.map (Slot.shift s.stack), next.shift s.stack)

theorem tableStep_exact (s : State) (arg : Arg) (member : arg ∈ args) (h : legal s) :
    tableStep s arg = some (step s arg) := by
  obtain ⟨keyPresent, result⟩ := normalize_transition s arg member h
  have found : transitions.find? (fun key => decide (key = (s.origin, arg))) =
      some (s.origin, arg) := by
    cases eq : transitions.find? (fun key => decide (key = (s.origin, arg))) with
    | none => exact False.elim (List.find?_eq_none.mp eq _ keyPresent (by simp))
    | some key =>
      have selected := List.find?_some (p := fun entry => decide (entry = (s.origin, arg))) eq
      exact congrArg some (of_decide_eq_true selected)
  unfold tableStep transitionTable
  simp only [List.find?_map, Function.comp_def, found]
  exact congrArg some result.symm

def tableAllocate (s : State) : List Arg → Option (List (List Slot) × State)
  | [] => some ([], s)
  | arg :: rest => do
    let (used, next) ← tableStep s arg
    let (tail, final) ← tableAllocate next rest
    return (used :: tail, final)

/-- The finite transition table covers whole calls, including unbounded
    spill counts, for the admitted named argument classes. -/
theorem tableAllocate_exact (s : State) (input : List Arg)
    (bounded : legal s) (admitted : ∀ arg ∈ input, arg ∈ args) :
    tableAllocate s input = some (allocate s input) := by
  induction input generalizing s with
  | nil => rfl
  | cons arg rest ih =>
    have present := admitted arg (by simp)
    have restAdmitted : ∀ next ∈ rest, next ∈ args := by
      intro next member
      exact admitted next (by simp [member])
    simp [tableAllocate, allocate, tableStep_exact s arg present bounded,
      ih (step s arg).2 (step_legal s arg bounded) restAdmitted]

def label : Arg → String
  | .int => "i"
  | .fp => "s"
  | .intInt => "ii"
  | .intFp => "is"
  | .fpInt => "si"
  | .fpFp => "ss"
  | .memory slots => String.mk (List.replicate slots 'm')
  | .classified _ payload => String.mk (payload.map fun word => match word with
      | .int => 'i'
      | .fp => 's')

def slotLabel : Slot → String
  | .gp i => s!"g{i}"
  | .sse i => s!"x{i}"
  | .stack i => s!"m{i}"

def csvRow (s : State) (arg : Arg) : String :=
  let (placed, next) := step s arg
  String.intercalate "," [toString s.gp, toString s.sse, label arg,
    String.intercalate "+" (placed.map slotLabel), toString next.gp,
    toString next.sse, toString next.stack]

end AbiLean.SysvCallAllocation
