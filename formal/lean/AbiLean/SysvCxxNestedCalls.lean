import AbiLean.HiddenContracts
import AbiLean.PackIndexing

/- A two-eightbyte wrapper containing either INTEGER/SSE, SSE/INTEGER or
   INTEGER/INTEGER. Both mixed orders use one register of each class. -/
namespace AbiLean.SysvCxxNestedCalls

open AbiLean.HiddenContracts

inductive Layout
  | integerSse | sseInteger | integerInteger
  deriving DecidableEq

inductive Probe
  | registerArg | stackArg | returned
  deriving DecidableEq

abbrev Edit := Layout × Layout
abbrev Words := Nat × Nat

def layouts : List Layout := [.integerSse, .sseInteger, .integerInteger]
def edits : List Edit := layouts.flatMap fun old => layouts.map fun new => (old, new)

theorem complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem unique : edits.Nodup := by decide

def integerPayload (l : Layout) : Bool := l == .integerInteger
def reversedFields (l : Layout) : Bool := l == .sseInteger

def value (p : Probe) (e : Edit) : Words :=
  let classChanged := integerPayload e.1 != integerPayload e.2
  match p with
  | .registerArg =>
    (17, if classChanged then (if integerPayload e.1 then 0x4008000000000000 else 0x4000000000000000)
         else 0x3ff0000000000000)
  | .returned =>
    (17, if classChanged then (if integerPayload e.1 then 0x4014000000000000 else 0x4018000000000000)
         else 0x3ff0000000000000)
  | .stackArg =>
    if reversedFields e.1 != reversedFields e.2 then (0x3ff0000000000000, 17)
    else (17, 0x3ff0000000000000)

def schedule : List Probe := [.registerArg, .stackArg]

def observe (probes : List Probe) (e : Edit) : List (Words × Words) :=
  probes.map fun p => (value p (e.1, e.1), value p e)

def broken (e : Edit) : Bool := e.1 != e.2

theorem detects : Exact (observe schedule) broken := by
  refine ⟨fun values => values.any fun (a, b) => a != b, ?_⟩
  intro ⟨old, new⟩
  cases old <;> cases new <;> rfl

theorem needs_stack (qs : List Probe) (missing : .stackArg ∉ qs) :
    ¬ Exact (observe qs) broken := by
  intro exactness
  have same : observe qs (.integerSse, .integerSse) =
      observe qs (.integerSse, .sseInteger) := by
    apply List.map_congr_left
    intro q member
    cases q with
    | stackArg => exact False.elim (missing member)
    | registerArg | returned => rfl
  cases exactness.same_label _ _ same

theorem needs_register (qs : List Probe) (missing : .registerArg ∉ qs)
    (noReturn : .returned ∉ qs) : ¬ Exact (observe qs) broken := by
  intro exactness
  have same : observe qs (.integerSse, .integerSse) =
      observe qs (.integerSse, .integerInteger) := by
    apply List.map_congr_left
    intro q member
    cases q with
    | registerArg => exact False.elim (missing member)
    | returned => exact False.elim (noReturn member)
    | stackArg => rfl
  cases exactness.same_label _ _ same

theorem minimum (qs : List Probe) (exactness : Exact (observe qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => exact False.elim (needs_stack [] (by simp) exactness)
  | cons q rest =>
    cases rest with
    | nil =>
      cases q with
      | registerArg => exact False.elim (needs_stack [.registerArg] (by decide) exactness)
      | returned => exact False.elim (needs_stack [.returned] (by decide) exactness)
      | stackArg => exact False.elim (needs_register [.stackArg] (by decide) (by decide) exactness)
    | cons _ _ => simp [schedule]

def key (e : Edit) : Option Edit := if broken e then some e else none
def canonical (e : Edit) : Edit := (key e).getD (.integerSse, .integerSse)
def basis : List Edit := edits.filter fun e => canonical e == e

theorem canonical_mem (e : Edit) : canonical e ∈ basis := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem basis_size : basis.length = 7 := by decide
theorem keys_unique : (basis.map key).Nodup := by decide

theorem diagnostic_transfer {Obs : Type} (scan : Edit → Obs)
    (agrees : ∀ e, scan e = scan (canonical e)) (e : Edit) :
    scan e ∈ basis.map scan :=
  List.mem_map.mpr ⟨_, canonical_mem e, (agrees e).symm⟩

theorem diagnostic_minimum {Obs : Type} (scan : Edit → Obs) (selected : List Edit)
    (separates : ∀ a b, scan a = scan b → key a = key b)
    (covers : ∀ e, scan e ∈ selected.map scan) :
    7 ≤ selected.length := by
  have subset : basis.map key ⊆ selected.map key := by
    intro k member
    obtain ⟨e, _, eq⟩ := List.mem_map.mp member
    obtain ⟨r, hr, agrees⟩ := List.mem_map.mp (covers e)
    exact List.mem_map.mpr ⟨r, hr, (separates r e agrees).trans eq⟩
  simpa only [List.length_map, basis_size] using
    PackIndexing.required_length _ _ keys_unique subset

def label : Layout → String
  | .integerSse => "integer-sse"
  | .sseInteger => "sse-integer"
  | .integerInteger => "integer-integer"

def caseName (e : Edit) : String := s!"{label e.1}-to-{label e.2}"

end AbiLean.SysvCxxNestedCalls
