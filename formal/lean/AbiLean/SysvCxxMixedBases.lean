import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxMixedBases

open AbiLean.HiddenContracts

abbrev Profile := Bool × Bool

def profiles : List Profile :=
  [true, false].flatMap fun shared => [false, true].map fun swap => (shared, swap)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨a, b⟩
  cases a <;> cases b <;> decide

def caseName (p : Profile) : String :=
  (if p.1 then "shared" else "distinct") ++ "-" ++ (if p.2 then "swapped" else "ordered")

def shape : List Nat := [16, 16]

/-- Carrier base, empty base, and derived payload. -/
def offsets (p : Profile) : List Nat :=
  if p.1 then if p.2 then [4, 0, 8] else [0, 4, 4] else [0, 0, 4]

def oldOffsets (p : Profile) : List Nat := offsets (p.1, false)

def broken (p : Profile) : Bool := offsets p != oldOffsets p

def carrier (p : Profile) : Nat := (offsets p).headD 0

theorem carrier_suffices : Exact carrier broken := by
  refine ⟨fun n => n != 0, ?_⟩
  intro ⟨s, w⟩
  cases s <;> cases w <;> rfl

theorem shape_insufficient : ¬ Exact (fun _ : Profile => shape) broken := by
  intro h
  cases h.same_label (true, false) (true, true) rfl

/-- Normalize report records to the base order and the layout findings. -/
def reportKey (p : Profile) : Bool × Bool := (p.2, broken p)

theorem l2_suffices : Exact reportKey broken := ⟨Prod.snd, fun _ => rfl⟩

def audited (p : Profile) : List Nat × List Nat × (Bool × Bool) :=
  (oldOffsets p, offsets p, reportKey p)

theorem audited_injective (p q : Profile) : audited p = audited q → p = q := by
  rcases p with ⟨a, b⟩
  rcases q with ⟨c, d⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem minimum_audit (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, audited p = audited q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs (by decide)
  intro p _
  obtain ⟨q, hq, same⟩ := covers p
  exact (audited_injective p q same).symm ▸ hq

end AbiLean.SysvCxxMixedBases

namespace AbiLean.SysvCxxMixedBases

/- Within Layout the complete size is fixed by alignas(16). A repeated
   Tag cannot share an address. A nonempty Carrier placed after that
   conflict starts at the next four-byte boundary. Empty contributes no
   data bytes. The tail follows Carrier's int. -/
def placed (p : Profile) : List Nat :=
  let data := if p.1 && p.2 then 4 else 0
  let empty := if p.1 && !p.2 then 4 else 0
  [data, empty, data + 4]

theorem placement_exact (p : Profile) : placed p = offsets p := by
  rcases p with ⟨a, b⟩
  cases a <;> cases b <;> decide

abbrev Diagnostic := String × String × String × String × String × String
local instance : DecidableEq Diagnostic := by unfold Diagnostic; infer_instance

def movedBase (base x y : String) : Diagnostic :=
  ("base_class_offset_changed", "Layout", "", x, y,
    s!"Base class '{base}' moved within 'Layout' ({x} → {y} bits). Existing binaries can use the old `this`-pointer adjustment and address the wrong base subobject.")

def changes (p : Profile) (headers : Bool) : List Diagnostic :=
  let order : Diagnostic :=
    ("base_class_position_changed", "Layout", "", "['Carrier', 'Empty']", "['Empty', 'Carrier']",
     "Base class order changed: Layout." ++ if broken p then "" else
      " Every member and every base a client can use keeps its offset, so existing binaries are unaffected.")
  let size : Diagnostic :=
    ("tail_padding_reuse_changed", "Layout", "", "64", "96",
     "'Layout' data size changed (64 → 96 bits) while sizeof stayed 128 bits. A derived class may reuse this type's tail padding, so a derived layout can shift even though sizeof is unchanged.")
  let field : Diagnostic :=
    ("type_field_offset_changed", "Layout", "tail", "32", "64",
     "Field offset changed: Layout::tail (32 → 64 bits)")
  if broken p then
    [field, movedBase "Empty" "32" "0", movedBase "Carrier" "0" "32"] ++
      (if headers then [size] else []) ++ [order]
  else if p.2 then [order] else []

def report (p : Profile) (headers : Bool) :=
  (if broken p then "BREAKING" else if p.2 then "COMPATIBLE" else "NO_CHANGE",
   changes p headers)

def representatives : List (Profile × Bool) :=
  [((false, false), false), ((false, true), false),
   ((true, true), false), ((true, true), true)]

def reduce (p : Profile) (headers : Bool) : Profile × Bool :=
  ((broken p, p.2), broken p && headers)

set_option maxRecDepth 4096 in
theorem exact_report (p : Profile) (headers : Bool) :
    let r := reduce p headers
    r ∈ representatives ∧ report p headers = report r.1 r.2 := by
  rcases p with ⟨a, b⟩
  cases a <;> cases b <;> cases headers <;> decide

set_option maxRecDepth 4096 in
theorem minimum_reports (samples : List (Profile × Bool))
    (covers : ∀ p h, report p h ∈ samples.map (fun t => report t.1 t.2)) :
    4 ≤ samples.length := by
  let result := fun t : Profile × Bool => report t.1 t.2
  have bound := PackIndexing.required_length (representatives.map result)
    (samples.map result) (by decide) (by
      intro x hx
      obtain ⟨r, _, rfl⟩ := List.mem_map.mp hx
      exact covers r.1 r.2)
  simpa [representatives] using bound

end AbiLean.SysvCxxMixedBases
