import AbiLean.SysvCallAllocation

/- C/GNU C++ flexible callback slots. Each callback has one typed operand,
   a double sentinel, an integer sentinel, and one scalar result. Its
   containing record has an eight-byte header and eight-byte pointer slots. -/
namespace AbiLean.SysvFlexibleCallbacks

open SysvCallAllocation

inductive Scalar | integer | sse
  deriving DecidableEq

def arg : Scalar → Arg
  | .integer => .int | .sse => .fp

def label : Scalar → String
  | .integer => "i" | .sse => "s"

def resultRegister : Scalar → String
  | .integer => "rax" | .sse => "xmm0"

structure Signature where
  input : Scalar
  output : Scalar
  deriving DecidableEq

def scalarTypes : List Scalar := [.integer, .sse]
def signatures : List Signature := scalarTypes.flatMap fun a => scalarTypes.map fun r => ⟨a, r⟩

theorem signatures_cover (s : Signature) : s ∈ signatures := by
  cases s with
  | mk a r => cases a <;> cases r <;> decide

def slotOffset (_ : Signature) (index : Nat) : Nat := 8 + 8 * index

theorem tail_slot_independent (old new : Signature) (index : Nat) :
    slotOffset old index = slotOffset new index := rfl

def arguments (s : Signature) : List (List Slot) :=
  (allocate ⟨0, 0, 0⟩ [arg s.input, .fp, .int]).1

theorem argument_routes (s : Signature) :
    arguments s = if s.input = .integer then [[.gp 0], [.sse 0], [.gp 1]]
      else [[.sse 0], [.sse 1], [.gp 0]] := by
  cases s with
  | mk a r => cases a <;> rfl

def key (old new : Signature) : Bool × Bool :=
  (decide (arguments old ≠ arguments new), decide (resultRegister old.output ≠ resultRegister new.output))

theorem axes_independent (old new : Signature) :
    key old new = (decide (old.input ≠ new.input), decide (old.output ≠ new.output)) := by
  cases old with
  | mk ai ar =>
    cases new with
    | mk bi br => cases ai <;> cases ar <;> cases bi <;> cases br <;> decide

def fixtures : List (Signature × Signature) :=
  signatures.flatMap fun old => signatures.map fun new => (old, new)

def basis : List (Signature × Signature) := signatures.map fun new => (⟨.integer, .integer⟩, new)

theorem fixture_count : fixtures.length = 16 := by decide
theorem basis_count : basis.length = 4 := by decide

theorem basis_covers (old new : Signature) :
    key old new ∈ basis.map (fun f => key f.1 f.2) := by
  cases old with
  | mk ai ar =>
    cases new with
    | mk bi br => cases ai <;> cases ar <;> cases bi <;> cases br <;> decide

theorem basis_minimum (schedule : List (Signature × Signature))
    (covers : ∀ f ∈ fixtures, key f.1 f.2 ∈ schedule.map (fun p => key p.1 p.2)) :
    4 ≤ schedule.length := by
  have unique : (basis.map (fun f => key f.1 f.2)).Nodup := by decide
  have subset : basis.map (fun f => key f.1 f.2) ⊆ schedule.map (fun f => key f.1 f.2) := by
    intro value member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    obtain ⟨s, hs, rfl⟩ := List.mem_map.mp hf
    exact covers _ (List.mem_flatMap.mpr ⟨_, by decide, List.mem_map.mpr ⟨s, hs, rfl⟩⟩)
  simpa only [List.length_map, basis_count] using PackIndexing.required_length _ _ unique subset

def csvRow (f : Signature × Signature) : String :=
  let (a, r) := key f.1 f.2
  ",".intercalate [label f.1.input, label f.1.output, label f.2.input, label f.2.output,
    if a then "arg" else "same", if r then "result" else "same"]

end AbiLean.SysvFlexibleCallbacks
