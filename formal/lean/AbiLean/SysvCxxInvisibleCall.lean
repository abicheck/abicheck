import AbiLean.ApiBasis.Class
import AbiLean.SysvAggregateClassification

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

def row (f : Fixture) : String :=
  let locations := (trace f).1
  String.intercalate "," ([toString f.receiver.toNat, toString f.copy.toNat,
    toString f.destructor.toNat, toString f.gp, toString f.sse] ++
    locations.map (fun words => String.intercalate "+" (words.map slotLabel)))

end AbiLean.SysvCxxInvisibleCall
