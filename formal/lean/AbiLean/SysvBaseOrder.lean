/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.Layout
import AbiLean.PackIndexing

/- Itanium §2.4, two nonempty nonvirtual direct bases of a non-dynamic
struct, no other components. Both bases consist entirely of 4-byte ints,
so dsize = sizeof and nvalign = 4. No conflict at the aligned end. -/
namespace AbiLean.SysvBaseOrder

inductive Base where | left | right deriving DecidableEq

structure Decl where
  reversed : Bool
  explicitLeft : Bool
  explicitRight : Bool
  deriving DecidableEq

def decode (i : Nat) : Decl :=
  ⟨i % 2 == 1, i / 2 % 2 == 1, i / 4 % 2 == 1⟩

theorem covers (d : Decl) : ∃ i ∈ List.range 8, decode i = d := by
  rcases d with ⟨a,b,c⟩
  cases a <;> cases b <;> cases c <;> simp [List.range_succ] <;> decide

def size : Base → Nat | .left => 4 | .right => 8
def first (d : Decl) : Base := if d.reversed then .right else .left
def second (d : Decl) : Base := if d.reversed then .left else .right

def offset (d : Decl) (b : Base) :=
  if b = first d then 0 else Layout.alignUp (size (first d)) 4

theorem same_size (d : Decl) :
    Layout.alignUp (offset d (second d) + size (second d)) 4 = 12 := by
  rcases d with ⟨a,b,c⟩
  cases a <;> simp [offset,second,first,size,Layout.alignUp]

def broken (a b : Decl) := a.reversed != b.reversed

theorem witness (a b : Decl) :
    broken a b = true ↔ ∃ k : Base, offset a k ≠ offset b k := by
  rcases a with ⟨i,_,_⟩
  rcases b with ⟨j,_,_⟩
  cases i <;> cases j <;> simp [broken,offset,first] <;> exact ⟨.left, by decide⟩

/-- Concrete stores at byte offsets in the writer's object. -/
def word (d : Decl) (address : Nat) : Nat :=
  if address = offset d .left then 11 else
  if address = offset d .right then 22 else
  if address = offset d .right + 4 then 33 else 0

def reads (a b : Decl) :=
  (word a (offset b .left), word a (offset b .right), word a (offset b .right + 4))

theorem reader (a b : Decl) :
    broken a b = true ↔ reads a b ≠ (11,22,33) := by
  rcases a with ⟨i,_,_⟩
  rcases b with ⟨j,_,_⟩
  cases i <;> cases j <;> simp [broken,reads,word,offset,first,size,Layout.alignUp]

def name : Base → String | .left => "Left" | .right => "Right"
def order (d : Decl) := s!"['{name (first d)}', '{name (second d)}']"

def moved (a b : Decl) (k : Base) : List String :=
  let x := offset a k * 8
  let y := offset b k * 8
  ["base_class_offset_changed", "Pair",
   s!"Base class '{name k}' moved within 'Pair' ({x} → {y} bits). Existing binaries can use the old `this`-pointer adjustment and address the wrong base subobject.",
   toString x, toString y]

def report (a b : Decl) : List String :=
  if broken a b then
    ["BREAKING", "4"] ++ moved a b (first b) ++ moved a b (second b) ++
    ["base_class_position_changed", "Pair", "Base class order changed: Pair.", order a, order b,
     "soname_bump_recommended", "DT_SONAME",
     "1 binary-incompatible change(s) detected but SONAME remains 'libv.so'. Consumers linked against 'libv.so' will encounter runtime failures. Recommended: bump SONAME to signal the ABI break.",
     "libv.so", "libv.so"]
  else ["NO_CHANGE", "0"]

def basis : List (Nat × Nat) := [(0,0), (0,1), (1,0)]
def canonical (a b : Decl) : Nat × Nat :=
  if broken a b then (a.reversed.toNat,b.reversed.toNat) else (0,0)

def view (p : Nat × Nat) :=
  let a := decode p.1
  let b := decode p.2
  (broken a b, report a b)

theorem preserves (a b : Decl) :
    canonical a b ∈ basis ∧ view (canonical a b) = (broken a b, report a b) := by
  rcases a with ⟨i,_,_⟩
  rcases b with ⟨j,_,_⟩
  cases i <;> cases j <;> exact ⟨by simp [canonical,broken,basis], rfl⟩

def diagnostics (p : Nat × Nat) := (view p).2

theorem minimum (ps : List (Nat × Nat))
    (h : ∀ p ∈ basis, diagnostics p ∈ ps.map diagnostics) : 3 ≤ ps.length := by
  have sub : basis.map diagnostics ⊆ ps.map diagnostics := by
    intro v hv
    obtain ⟨p,hp,rfl⟩ := List.mem_map.mp hv
    exact h p hp
  have bound := PackIndexing.required_length _ _ (by decide : (basis.map diagnostics).Nodup) sub
  simpa [basis] using bound

theorem need_both : (view (0,1)).1 ≠ (view (0,0)).1 ∧
    (view (0,1)).1 ≠ (view (1,1)).1 := by decide

def exportRows : IO Unit := do
  for i in List.range 8 do
    for j in List.range 8 do
      let a := decode i
      let b := decode j
      let p := canonical a b
      let cols := [i,j,p.1,p.2,offset a .left,offset a .right,offset b .left,offset b .right]
      let row := cols.map toString ++ [toString (broken a b)] ++ report a b
      IO.println (String.intercalate "," (row.map fun s => "\"" ++ s.replace "\"" "\"\"" ++ "\""))

end AbiLean.SysvBaseOrder
