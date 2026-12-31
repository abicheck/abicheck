import AbiLean.ApiBasis.Class
import AbiLean.SysvAggregateClassification
import AbiLean.SysvVectorStack

namespace AbiLean.SysvCxxInvisibleCall
open SysvCallAllocation

private def inputCopy : ApiBasis.Member :=
  { role := .ctor
    fn := { name := "InputLeaf", scope := ["InputLeaf"]
            params := [.ref (.const (.named "InputLeaf"))], ret := .void, member := true } }

private def outputDestructor : ApiBasis.Member :=
  { role := .dtor
    fn := { name := "~OutputLeaf", scope := ["OutputLeaf"]
            ret := .void, member := true, isNoexcept := true } }

private def inputLeaf (changed : Bool) : ApiBasis.Class :=
  { name := "InputLeaf", members := if changed then [inputCopy] else [] }

private def outputLeaf (changed : Bool) : ApiBasis.Class :=
  { name := "OutputLeaf", members := if changed then [outputDestructor] else [] }

private def wrapped (name : String) (leaf : ApiBasis.Class) : ApiBasis.Class :=
  { name, parts := [leaf.name], fields := [{ ty := .named leaf.name }, { ty := .double }] }

private def header (copy dtor : Bool) : ApiBasis.Header :=
  { classes := [inputLeaf copy, outputLeaf dtor,
    wrapped "Input" (inputLeaf copy), wrapped "Output" (outputLeaf dtor)] }

theorem contained_copy (copy dtor : Bool) :
    ApiBasis.pass (header copy dtor) (.named "Input") =
      (if copy then .address else .slot (.record "Input")) := by
  cases copy <;> cases dtor <;> decide

theorem contained_destructor (copy dtor : Bool) :
    ApiBasis.passBack (header copy dtor) (.named "Output") =
      (if dtor then .address else .slot (.record "Output")) := by
  cases copy <;> cases dtor <;> decide

/-- The ABI has already classified the trivial alternative. Only its
    lowered argument is replaced when the object is passed by address. -/
def parameter (indirect : Bool) (classified : Arg) : Arg :=
  if indirect then .int else classified

def mixed : Arg := SysvAggregateClassification.lower (.record (.scalar .u64) [.scalar .f64])

theorem mixed_classification : mixed = .classified 2 [.int, .fp] := by decide

theorem direct_result_registers :
    SysvAggregateClassification.resultRegisters mixed = some [.gp 0, .sse 0] := by decide

/-- The indirect result precedes the receiver. Both are ordinary INTEGER
    arguments at this boundary, independent of subsequent user arguments. -/
def hidden (receiver result : Bool) : List Arg :=
  (if result then [.int] else []) ++ (if receiver then [.int] else [])

def entry (receiver result : Bool) : State :=
  ⟨result.toNat + receiver.toNat, 0, 0⟩

theorem hidden_prefix (receiver result : Bool) (tail : List Arg) :
    allocate ⟨0, 0, 0⟩ (hidden receiver result ++ tail) =
      (((allocate ⟨0, 0, 0⟩ (hidden receiver result)).1 ++
          (allocate (entry receiver result) tail).1),
        (allocate (entry receiver result) tail).2) := by
  have state : (allocate ⟨0, 0, 0⟩ (hidden receiver result)).2 = entry receiver result := by
    cases receiver <;> cases result <;> rfl
  rw [allocate_append, state]

theorem receiver_after_result :
    (allocate ⟨0, 0, 0⟩ (hidden true true)).1 = [[.gp 0], [.gp 1]] := rfl

theorem invisible_pointer_exhausted (s : State) (full : 6 ≤ s.gp) :
    step s (parameter true .intFp) =
      ([.stack s.stack], { s with stack := s.stack + 1 }) := by
  have rejected : ¬ s.gp + 1 ≤ 6 := by omega
  simp [parameter, step, fits, registerEligible, demand, words, rejected, stackSlots,
    List.range_succ]

structure Fixture where
  receiver : Bool
  copy : Bool
  destructor : Bool
  gp : Nat
  sse : Nat
  deriving DecidableEq

def bits := [false, true]
def gpPrefixes := List.range 7
def ssePrefixes := List.range 9

def fixtures : List Fixture :=
  bits.flatMap fun receiver => bits.flatMap fun copy => bits.flatMap fun dtor =>
    gpPrefixes.flatMap fun g => ssePrefixes.map fun f => ⟨receiver, copy, dtor, g, f⟩

theorem fixture_coverage (f : Fixture) (gp : f.gp ∈ gpPrefixes) (fp : f.sse ∈ ssePrefixes) :
    f ∈ fixtures := by
  have member (b : Bool) : b ∈ bits := by cases b <;> decide
  exact List.mem_flatMap.mpr ⟨f.receiver, member _, List.mem_flatMap.mpr
    ⟨f.copy, member _, List.mem_flatMap.mpr ⟨f.destructor, member _, List.mem_flatMap.mpr
      ⟨f.gp, gp, List.mem_map.mpr ⟨f.sse, fp, by cases f; rfl⟩⟩⟩⟩⟩

set_option maxRecDepth 4096 in
theorem fixture_count : fixtures.length = 504 := by decide

def userPrefix (f : Fixture) : List Arg := List.replicate f.gp .int ++ List.replicate f.sse .fp

def suffix (f : Fixture) : List Arg := [parameter f.copy mixed, .int, .fp]

def trace (f : Fixture) : List (List Slot) × State :=
  allocate ⟨0, 0, 0⟩ (hidden f.receiver f.destructor ++ userPrefix f ++ suffix f)

def relative (s : State) : Slot → Slot
  | .gp i => .gp (i - s.gp)
  | .sse i => .sse (i - s.sse)
  | .stack i => .stack (i - s.stack)

/-- Preserve the two hidden-pointer decisions, receiver presence, and the
    positions relative to the end of the explicit scalar prefix. -/
def key (f : Fixture) : Bool × Bool × Bool × List (List Slot) :=
  let before := (allocate (entry f.receiver f.destructor) (userPrefix f)).2
  (f.receiver, f.copy, f.destructor, (allocate before (suffix f)).1.map (List.map (relative before)))

/-- Keep only the pressure that can affect the mixed value and the two
    scalar continuations. Saturated GP prefixes keep a zero-based cursor. -/
def normalize (f : Fixture) : Fixture :=
  let before := entry f.receiver f.destructor
  let usedGp := before.gp + f.gp
  let gpDemand := if !f.copy && f.sse == 8 then 1 else 2
  let sseDemand := if f.copy || decide (6 ≤ usedGp) then 1 else 2
  { f with
    gp := if usedGp + gpDemand ≤ 6 then 0 else min f.gp (6 - before.gp)
    sse := if f.sse + sseDemand ≤ 8 then 0 else f.sse }

def basis : List Fixture := fixtures.filter fun f => normalize f == f

private theorem fixture_bounds (f : Fixture) (member : f ∈ fixtures) :
    f.gp < 7 ∧ f.sse < 9 := by
  obtain ⟨receiver, _, receiverRows⟩ := List.mem_flatMap.mp member
  obtain ⟨copy, _, copyRows⟩ := List.mem_flatMap.mp receiverRows
  obtain ⟨dtor, _, dtorRows⟩ := List.mem_flatMap.mp copyRows
  obtain ⟨gp, gpMem, gpRows⟩ := List.mem_flatMap.mp dtorRows
  obtain ⟨sse, sseMem, shape⟩ := List.mem_map.mp gpRows
  subst f
  exact ⟨List.mem_range.mp gpMem, List.mem_range.mp sseMem⟩

private theorem normalize_gp (f : Fixture) : (normalize f).gp ≤ f.gp := by
  unfold normalize
  dsimp only
  split <;> (try split) <;> omega

private theorem normalize_sse (f : Fixture) : (normalize f).sse ≤ f.sse := by
  unfold normalize
  dsimp only
  split <;> (try split) <;> omega

set_option maxRecDepth 4096 in
set_option maxHeartbeats 5000000 in
theorem basis_covers (f : Fixture) (member : f ∈ fixtures) : key f ∈ basis.map key := by
  have checked : fixtures.all (fun p =>
      decide (normalize (normalize p) = normalize p ∧ key (normalize p) = key p)) = true := by decide
  have agrees := of_decide_eq_true (List.all_eq_true.mp checked f member)
  have bounds := fixture_bounds f member
  have inFixtures : normalize f ∈ fixtures := fixture_coverage _
    (List.mem_range.mpr (Nat.lt_of_le_of_lt (normalize_gp f) bounds.1))
    (List.mem_range.mpr (Nat.lt_of_le_of_lt (normalize_sse f) bounds.2))
  exact List.mem_map.mpr ⟨normalize f, List.mem_filter.mpr ⟨inFixtures, by simp [agrees.1]⟩, agrees.2⟩

set_option maxRecDepth 4096 in
theorem basis_count : basis.length = 52 := by decide

set_option maxHeartbeats 5000000 in
set_option maxRecDepth 4096 in
theorem basis_minimum (selected : List Fixture)
    (covers : ∀ f ∈ fixtures, key f ∈ selected.map key) : 52 ≤ selected.length := by
  have unique : (basis.map key).Nodup := by decide
  have subset : basis.map key ⊆ selected.map key := by
    intro k member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    exact covers f (List.mem_filter.mp hf).1
  simpa only [List.length_map, basis_count] using PackIndexing.required_length _ _ unique subset

private theorem step_gp_monotone (s : State) (arg : Arg) : s.gp ≤ (step s arg).2.gp := by
  unfold step
  split <;> (dsimp only; omega)

private theorem allocate_gp_monotone (s : State) (args : List Arg) :
    s.gp ≤ (allocate s args).2.gp := by
  induction args generalizing s with
  | nil => exact Nat.le_refl _
  | cons arg rest ih => exact Nat.le_trans (step_gp_monotone s arg) (ih (step s arg).2)

private theorem entry_legal (receiver dtor : Bool) : legal (entry receiver dtor) := by
  cases receiver <;> cases dtor <;> unfold legal entry <;> decide

private theorem relative_shift (s : State) (delta : Nat) (slot : Slot) :
    relative (s.shift delta) (slot.shift delta) = relative s slot := by
  cases slot <;> simp [State.shift, Slot.shift, relative] <;> omega

private theorem relative_map_shift (s : State) (delta : Nat) (groups : List (List Slot)) :
    (groups.map (List.map (Slot.shift delta))).map (List.map (relative (s.shift delta))) =
      groups.map (List.map (relative s)) := by
  simp [List.map_map, Function.comp_def, relative_shift]

private def atPressure (receiver copy dtor : Bool) (s : State) : Fixture :=
  ⟨receiver, copy, dtor, s.gp - (entry receiver dtor).gp, s.sse⟩

private theorem pressure_prefix (receiver copy dtor : Bool) (s : State)
    (bounded : legal s) (enough : (entry receiver dtor).gp ≤ s.gp) (zero : s.stack = 0) :
    (allocate (entry receiver dtor) (userPrefix (atPressure receiver copy dtor s))).2 = s := by
  have hiddenArgs : hidden receiver dtor = List.replicate (entry receiver dtor).gp .int := by
    cases receiver <;> cases dtor <;> rfl
  have combined : hidden receiver dtor ++ userPrefix (atPressure receiver copy dtor s) =
      reachingPrefix s := by
    rw [hiddenArgs]
    simp [userPrefix, atPressure, reachingPrefix, ← List.append_assoc, List.append_replicate_replicate,
      Nat.add_sub_of_le enough]
  exact (congrArg Prod.snd (hidden_prefix receiver dtor _)).symm.trans
    (combined ▸ pressures_reachable s bounded zero)

theorem pressure_transport (receiver copy dtor : Bool) (s : State)
    (bounded : legal s) (enough : (entry receiver dtor).gp ≤ s.gp) :
    let f := atPressure receiver copy dtor s
    let canonical := allocate (allocate (entry receiver dtor) (userPrefix f)).2 (suffix f)
    f ∈ fixtures ∧ allocate s (suffix f) =
      (canonical.1.map (List.map (Slot.shift s.stack)), canonical.2.shift s.stack) := by
  dsimp only
  have canonical := pressure_prefix receiver copy dtor s.origin bounded enough rfl
  change (allocate (entry receiver dtor) (userPrefix (atPressure receiver copy dtor s))).2 = s.origin at canonical
  have shift : s.origin.shift s.stack = s := by cases s; simp [State.origin, State.shift]
  refine ⟨fixture_coverage _ (List.mem_range.mpr ?_) (List.mem_range.mpr ?_), ?_⟩
  · have := bounded.1; simp [atPressure]; omega
  · have := bounded.2; simp [atPressure]; omega
  · rw [canonical, ← allocate_shift, shift]

/-- Any finite prefix in the ordinary eightbyte allocator has a canonical
    row. Translating its stack coordinates recovers the absolute suffix
    trace and final state, including after arbitrarily many spills. -/
theorem arbitrary_prefix_transport (receiver copy dtor : Bool) (args : List Arg) :
    let s := (allocate (entry receiver dtor) args).2
    let f := atPressure receiver copy dtor s
    let canonical := allocate (allocate (entry receiver dtor) (userPrefix f)).2 (suffix f)
    f ∈ fixtures ∧ allocate s (suffix f) =
      (canonical.1.map (List.map (Slot.shift s.stack)), canonical.2.shift s.stack) :=
  pressure_transport receiver copy dtor _ (allocate_legal _ _ (entry_legal receiver dtor))
    (allocate_gp_monotone _ _)

def pressureKey (receiver copy dtor : Bool) (s : State) :
    Bool × Bool × Bool × List (List Slot) :=
  (receiver, copy, dtor, (allocate s (suffix (atPressure receiver copy dtor s))).1.map
    (List.map (relative s)))

private theorem pressure_basis (receiver copy dtor : Bool) (s : State)
    (bounded : legal s) (enough : (entry receiver dtor).gp ≤ s.gp) :
    pressureKey receiver copy dtor s ∈ basis.map key := by
  obtain ⟨member, transport⟩ := pressure_transport receiver copy dtor s bounded enough
  let f := atPressure receiver copy dtor s
  let before := (allocate (entry receiver dtor) (userPrefix f)).2
  have origin : before = s.origin := pressure_prefix receiver copy dtor s.origin bounded enough rfl
  have shift : before.shift s.stack = s := by rw [origin]; cases s; simp [State.shift, State.origin]
  have slots := congrArg Prod.fst transport
  change (allocate s (suffix f)).1 =
    (allocate before (suffix f)).1.map (List.map (Slot.shift s.stack)) at slots
  change (receiver, copy, dtor, (allocate s (suffix f)).1.map (List.map (relative s))) ∈ basis.map key
  have relativeSlots := relative_map_shift before s.stack (allocate before (suffix f)).1
  rw [shift] at relativeSlots
  rw [slots, relativeSlots]
  exact basis_covers f member

def prefixKey (receiver copy dtor : Bool) (args : List Arg) :
    Bool × Bool × Bool × List (List Slot) :=
  pressureKey receiver copy dtor (allocate (entry receiver dtor) args).2

/-- The 52-row basis also covers the relative suffix observations reached
    by every finite ordinary prefix. -/
theorem arbitrary_prefix_basis (receiver copy dtor : Bool) (args : List Arg) :
    prefixKey receiver copy dtor args ∈ basis.map key :=
  pressure_basis receiver copy dtor _ (allocate_legal _ _ (entry_legal receiver dtor))
    (allocate_gp_monotone _ _)

theorem arbitrary_prefix_minimum (selected : List Fixture)
    (covers : ∀ receiver copy dtor args, prefixKey receiver copy dtor args ∈ selected.map key) :
    52 ≤ selected.length := by
  apply basis_minimum selected
  intro f _
  exact covers f.receiver f.copy f.destructor (userPrefix f)

private theorem mixed_step_bounds (frame : SysvVectorStack.Frame) (arg : SysvVectorStack.MixedInput)
    (bounded : legal frame.args) :
    let next := (SysvVectorStack.putMixed frame arg).2.args
    legal next ∧ frame.args.gp ≤ next.gp := by
  cases arg with
  | packed input =>
    cases input with
    | scalar arg => exact ⟨step_legal frame.args arg bounded, step_gp_monotone frame.args arg⟩
    | vector width =>
      simp only [SysvVectorStack.putMixed, SysvVectorStack.put]
      split
      · rename_i free
        exact ⟨⟨bounded.1, by dsimp; omega⟩, Nat.le_refl _⟩
      · exact ⟨bounded, Nat.le_refl _⟩
  | extended shape => exact ⟨bounded, Nat.le_refl _⟩

private theorem mixed_prefix_bounds (frame : SysvVectorStack.Frame)
    (args : List SysvVectorStack.MixedInput) (bounded : legal frame.args) :
    let next := (SysvVectorStack.allocateMixed frame args).2.args
    legal next ∧ frame.args.gp ≤ next.gp := by
  induction args generalizing frame with
  | nil => exact ⟨bounded, Nat.le_refl _⟩
  | cons arg rest ih =>
    have stepBounds := mixed_step_bounds frame arg bounded
    have tailBounds := ih (SysvVectorStack.putMixed frame arg).2 stepBounds.1
    exact ⟨tailBounds.1, Nat.le_trans stepBounds.2 tailBounds.2⟩

/-- A prefix may consume vector registers, align vector spills, and pass
    x87 arguments in memory. All effects on this ordinary C++ suffix are
    captured by the final register counters and stack cursor. -/
theorem mixed_prefix_transport (receiver copy dtor : Bool) (args : List SysvVectorStack.MixedInput) :
    let s := (SysvVectorStack.allocateMixed ⟨entry receiver dtor, 2⟩ args).2.args
    let f := atPressure receiver copy dtor s
    let canonical := allocate (allocate (entry receiver dtor) (userPrefix f)).2 (suffix f)
    f ∈ fixtures ∧ allocate s (suffix f) =
      (canonical.1.map (List.map (Slot.shift s.stack)), canonical.2.shift s.stack) := by
  have bounds := mixed_prefix_bounds ⟨entry receiver dtor, 2⟩ args (entry_legal receiver dtor)
  exact pressure_transport receiver copy dtor _ bounds.1 bounds.2

theorem mixed_prefix_basis (receiver copy dtor : Bool) (args : List SysvVectorStack.MixedInput) :
    let s := (SysvVectorStack.allocateMixed ⟨entry receiver dtor, 2⟩ args).2.args
    pressureKey receiver copy dtor s ∈ basis.map key := by
  have bounds := mixed_prefix_bounds ⟨entry receiver dtor, 2⟩ args (entry_legal receiver dtor)
  exact pressure_basis receiver copy dtor _ bounds.1 bounds.2

theorem mixed_ordinary_suffix (frame : SysvVectorStack.Frame) (args : List Arg) :
    SysvVectorStack.allocateMixed frame (args.map fun arg => .packed (.scalar arg)) =
      ((allocate frame.args args).1, { frame with args := (allocate frame.args args).2 }) := by
  induction args generalizing frame with
  | nil => rfl
  | cons arg rest ih =>
    simp [SysvVectorStack.allocateMixed, SysvVectorStack.putMixed, SysvVectorStack.put, allocate, ih]

def row (f : Fixture) : String :=
  let locations := (trace f).1
  String.intercalate "," ([toString f.receiver.toNat, toString f.copy.toNat,
    toString f.destructor.toNat, toString f.gp, toString f.sse] ++
    locations.map (fun words => String.intercalate "+" (words.map slotLabel)))

end AbiLean.SysvCxxInvisibleCall

namespace AbiLean.SysvCxxInvisibleCall
open SysvCallAllocation

/- A matched SysV by-value slot with the same record identity, under
   consistent header and complete DWARF facts. Trivial means the two
   eightbytes of mixed. Nontrivial means one invisible address. -/
namespace TraitPair

structure Side where
  dwarf : Bool
  header : Bool
  deriving DecidableEq

def observed (e : Side) := e.dwarf || e.header

def width (s : State) (indirect : Bool) :=
  (step s (parameter indirect mixed)).1.length

theorem width_exact (s : State) (indirect : Bool) :
    width s indirect = if indirect then 1 else 2 := by
  cases indirect <;> simp [width, parameter, mixed_classification, step] <;>
    split <;> simp [registers, words, stackSlots]

theorem visible (s t : State) (a b : Bool) :
    width s a ≠ width t b ↔ a ≠ b := by
  rw [width_exact, width_exact]
  cases a <;> cases b <;> decide

inductive Route
  | missing | debug | declaration
  deriving DecidableEq

def route (l r : Side) : Route :=
  if l.dwarf && r.dwarf then .debug
  else if observed l && observed r then .declaration
  else .missing

def sample : Route → Side × Side
  | .missing => (⟨false, false⟩, ⟨false, false⟩)
  | .debug => (⟨true, false⟩, ⟨true, false⟩)
  | .declaration => (⟨false, true⟩, ⟨false, true⟩)

theorem covers (l r : Side) :
    let pair := sample (route l r)
    route pair.1 pair.2 = route l r := by
  generalize route l r = k
  cases k <;> rfl

def operand (i : Nat) (indirect : Bool) :=
  s!"p{i}:" ++ if indirect then "nontrivial" else "trivial"

abbrev Finding := String × String × String × String × String

/-- The verdict contributed by this slot. Other changes in the same
    report (including missing DWARF) are outside this projection. -/
def report (sym name : String) (i : Nat) (s t : State) (a b : Bool)
    (l r : Side) : Bool × Option Finding :=
  let x := operand i a
  let y := operand i b
  if width s a = width t b then (false, none)
  else match route l r with
    | .missing => (false, none)
    | .debug => (true, some ("value_abi_trait_changed", sym, x, y,
        s!"DWARF value-ABI trait changed: {sym} ({x} → {y})"))
    | .declaration => (true, some ("value_abi_trait_changed", sym, x, y,
        s!"C++ by-value parameter passing changed for {name}: {x} → {y}"))

theorem reduction (sym name : String) (i : Nat) (s t : State) (a b : Bool)
    (l r : Side) :
    let pair := sample (route l r)
    report sym name i s t a b l r =
      report sym name i (entry false false) (entry false false) a b pair.1 pair.2 := by
  simp only [report, width_exact, covers]

theorem requires_both (sym name : String) (i : Nat) (s t : State) (a b : Bool)
    (l r : Side) :
    (report sym name i s t a b l r).1 = true ↔
      a ≠ b ∧ observed l = true ∧ observed r = true := by
  simp only [report, width_exact]
  rcases l with ⟨ld, lh⟩
  rcases r with ⟨rd, rh⟩
  cases a <;> cases b <;> cases ld <;> cases lh <;> cases rd <;> cases rh <;>
    simp [route, observed]

end TraitPair
end AbiLean.SysvCxxInvisibleCall

namespace AbiLean.SysvCxxInvisibleCall.TraitPair

/-- Keep the original symbol and explicit parameter index. A hidden result
    pointer is not an explicit argument. Only the relative transport trace
    can be reused when the number of prefix arguments changes. -/
theorem prefixed_report (sym : String) (args : List SysvVectorStack.MixedInput)
    (l r : Side) :
    let s := (SysvVectorStack.allocateMixed ⟨entry false false, 2⟩ args).2.args
    let sides := sample (route l r)
    pressureKey false false false s ∈ basis.map key ∧
    pressureKey false true false s ∈ basis.map key ∧
    report sym sym args.length s s false true l r =
      report sym sym args.length (entry false false) (entry false false)
        false true sides.1 sides.2 := by
  exact ⟨mixed_prefix_basis false false false args,
    mixed_prefix_basis false true false args, reduction ..⟩

def scalarPrefix (g f : Nat) : List SysvVectorStack.MixedInput :=
  List.replicate g (.packed (.scalar .int)) ++
  List.replicate f (.packed (.scalar .fp)) ++ [.extended .scalar]

theorem parameter_index (g f : Nat) : (scalarPrefix g f).length = g + f + 1 := by
  simp [scalarPrefix, Nat.add_assoc]

def pressures := (List.range 7 ++ [9, 10]).flatMap fun g =>
  (List.range 9).map fun f => (g, f)

theorem pressure_count : pressures.length = 81 := by decide

theorem pressure_coverage (g f : Nat) (hg : g ≤ 6 ∨ g = 9 ∨ g = 10) (hf : f ≤ 8) :
    (g, f) ∈ pressures := by
  simp only [pressures, List.mem_flatMap]
  exact ⟨g, by simp; omega, List.mem_map.mpr ⟨f, List.mem_range.mpr (by omega), rfl⟩⟩

end AbiLean.SysvCxxInvisibleCall.TraitPair
