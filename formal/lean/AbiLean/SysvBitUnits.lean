/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ApiVariants.BitUnits
import AbiLean.PackIndexing

/- For C17 VRec with an unsigned char array m[1..8], no SONAME,
   one visible function int receive(struct VRec), and both DWARF records.
   Compare ordered field findings, their text, operands and affected export. -/
namespace AbiLean.SysvBitUnits
open ApiVariants.BitUnits
open ApiBasis.Record (barrier)

abbrev Prefix := Fin 8
abbrev Fields := List (String × Nat × Nat)

def start (n : Prefix) := barrier.start false (8 * (n.val + 1))
def bitsText (w : Nat) := if w = 32 then "bits=None" else s!"bits={w}"

def render (old new : Fields) : List String :=
  let fields := old.zip new
  let offsets := fields.flatMap fun ((f,o,_),(_,p,_)) =>
    if o = p then [] else ["type_field_offset_changed", "VRec",
      s!"Field offset changed: VRec::{f} ({o} → {p} bits)", toString o, toString p, f, "receive"]
  let widths := fields.flatMap fun ((f,_,w),(_,_,v)) =>
    if w = v then [] else ["field_bitfield_changed", "VRec",
      s!"Bitfield layout changed: VRec::{f}", bitsText w, bitsText v, f, "receive"]
  if old = new then ["NO_CHANGE"] else "BREAKING" :: (offsets ++ widths)

def report (n : Prefix) (x y : Shape) :=
  render (view (start n) x) (view (start n) y)

theorem verdict (n : Prefix) (x y : Shape) :
    (report n x y).head? = some "NO_CHANGE" ↔ (outcome x y).old = .keeps := by
  rw [access_exact (8 * (n.val+1))]
  unfold report start render
  simp only
  split <;> simp_all

def representative (n : Prefix) := if n.val < 4 then (0 : Prefix) else 4

theorem same_unit (n : Prefix) : start n = start (representative n) := by
  simp only [representative, start, barrier, ApiBasis.Record.bitsOf,
    ApiBasis.Record.Member.start, Layout.alignUp]
  split <;> simp <;> omega

theorem preserves (n : Prefix) (x y : Shape) :
    report n x y = report (representative n) x y := by
  unfold report
  rw [same_unit n]

def names := ["field_to_bitfield", "bitfield_to_field", "bitfield_width_absorbed",
    "bitfield_width_shifts", "bitfield_barrier_absorbed", "bitfield_barrier_shifts"]
def steps := names.filterMap edit
/-- At the transported record, take the two 32-bit units after m as one
    little-endian word. A one-hot old b value is a valid old argument. -/
abbrev Word := Fin 18446744073709551616

def offsetB (s : Shape) := ((view 0 s)[1]?.map (·.2.1)).getD 64

def readB (s : Shape) (w : Word) := (w.val / 2 ^ offsetB s) % 65536

def witness (s : Shape) : Word :=
  ⟨2 ^ offsetB s, by cases s <;> decide⟩

theorem loss_iff (x y : Shape) (h : (x,y) ∈ steps) :
    view 0 x ≠ view 0 y ↔ ∃ w, readB x w ≠ readB y w := by
  constructor
  · intro ne
    have tests : steps.all (fun p => decide (view 0 p.1 ≠ view 0 p.2 →
        readB p.1 (witness p.1) = 1 ∧ readB p.2 (witness p.1) ≠ 1)) = true := by decide
    have diff := (of_decide_eq_true (List.all_eq_true.mp tests _ h)) ne
    exact ⟨witness x, fun eq => diff.2 (eq.symm.trans diff.1)⟩
  · rintro ⟨w,hw⟩ eq
    exact hw (by simp only [readB, offsetB, eq])

theorem breaking_iff (n : Prefix) (x y : Shape) (h : (x,y) ∈ steps) :
    (report n x y).head? = some "BREAKING" ↔ ∃ w, readB x w ≠ readB y w := by
  rw [← loss_iff x y h]
  have same := verdict n x y
  unfold report render at *
  simp only [outcome] at same
  simp only
  split <;> rename_i eq <;> simp [eq] at same ⊢ <;> exact same

/-- Erasure counterexamples among these shapes and unchanged controls. -/
def facts (left right : Bool) (x y : Shape) :=
  (if left then some x else none, if right then some y else none)

theorem evidence (left right : Bool) :
    (∃ check : Option Shape × Option Shape → List String,
      ∀ x y, check (facts left right x y) = report 0 x y) ↔
      left = true ∧ right = true := by
  constructor
  · rintro ⟨_,agree⟩
    constructor
    · cases left with
      | true => rfl
      | false =>
        have bad : report 0 .full .spill = report 0 .spill .spill :=
          (agree .full .spill).symm.trans (agree .spill .spill)
        exact False.elim ((by decide : report 0 .full .spill ≠ report 0 .spill .spill) bad)
    · cases right with
      | true => rfl
      | false =>
        have bad : report 0 .full .spill = report 0 .full .full :=
          (agree .full .spill).symm.trans (agree .full .full)
        exact False.elim ((by decide : report 0 .full .spill ≠ report 0 .full .full) bad)
  · rintro ⟨rfl,rfl⟩
    exact ⟨fun (a,b) => report 0 (a.getD .full) (b.getD .full), fun _ _ => rfl⟩
def basis := steps.flatMap fun (x,y) =>
  if view 0 x = view 0 y then [((0 : Prefix),x,y)] else [((0 : Prefix),x,y),(4,x,y)]

def result (s : Prefix × Shape × Shape) := report s.1 s.2.1 s.2.2

theorem covered (n : Prefix) (x y : Shape) (h : (x,y) ∈ steps) :
    report n x y ∈ basis.map result := by
  rw [preserves]
  unfold representative
  have checks : steps.all (fun p =>
      decide (report 0 p.1 p.2 ∈ basis.map result) &&
      decide (report 4 p.1 p.2 ∈ basis.map result)) = true := by decide
  have both := List.all_eq_true.mp checks (x,y) h
  simp only [Bool.and_eq_true, decide_eq_true_eq] at both
  split
  · exact both.1
  · exact both.2

theorem minimum (suite : List (Prefix × Shape × Shape))
    (h : ∀ n x y, (x,y) ∈ steps → report n x y ∈ suite.map result) : 11 ≤ suite.length := by
  have unique : (basis.map result).Nodup := by decide
  have sub : basis.map result ⊆ suite.map result := by
    intro r hr
    obtain ⟨⟨n,x,y⟩,hp,rfl⟩ := List.mem_map.mp hr
    have ok : basis.all (fun p => decide (p.2 ∈ steps)) = true := by decide
    exact h n x y (of_decide_eq_true (List.all_eq_true.mp ok _ hp))
  have bound := PackIndexing.required_length _ _ unique sub
  rw [List.length_map, List.length_map] at bound
  exact bound

def exportRows : IO Unit := do
  for name in names do
    let some (x,y) := edit name | throw (IO.userError name)
    for n in ([0,4] : List Prefix) do
      let placements := (view (start n) x ++ view (start n) y).flatMap
        fun (_,o,w) => [toString o,toString w]
      IO.println (String.intercalate "\t" ([name,toString (n.val+1),
        if (n,x,y) ∈ basis then "basis" else "extra"] ++ placements ++ report n x y))

end AbiLean.SysvBitUnits
