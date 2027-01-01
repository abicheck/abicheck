/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordFamily
import AbiLean.HeaderPrint

/-! Check both the byte boundary on unused records and the arithmetic
of the 64-bit limit without constructing an exponentially large value. -/
namespace AbiLean.RecordSizeControls
open HeaderSyntax HeaderElab RecordLayout RecordBounds HeaderPrint HeaderRaw
open HeaderLex (Bytes)

def small : Bytes := bytes
  ("struct Leaf { int n; };\n" ++
   "struct Pair { struct Leaf a; struct Leaf b; };\n" ++
   "struct Box { struct Pair x; struct Pair y; };\n" ++
   "static const int cfg = 7;\n#define LOCAL\n")

def forwardRef : Bytes := bytes
  ("struct Pair { struct Leaf a; struct Leaf b; };\n" ++
   "struct Leaf { int n; };\n" ++
   "static const int cfg = 7;\n#define LOCAL\n")

def test (raw : Bytes) (limit : Nat) : Option Bool := do
  let ts ← HeaderText.header raw
  let h ← HeaderParse.parse ts
  return check h.defs limit

/-- The only initialized object is one int. The unused Box still needs
sixteen bytes. A forward reference fails even with a large limit. -/
theorem unused :
    ((elaborate small).bind fun e => SourceProjection.read e ⟨"cfg",[]⟩) = some 7 ∧
    test small 16 = some true ∧
    test small 15 = some false ∧
    test forwardRef ptrdiffMax = some false ∧
    (elaborate forwardRef).isSome = false := by decide +kernel

def label (n : Nat) := String.mk ('T' :: List.replicate n 'a')

def level (n : Nat) : Record :=
  ⟨label n,match n with
    | 0 => [(.scalar,"x")]
    | i+1 => [(.tag (label i),"a"),(.tag (label i),"b")]⟩

def family (n : Nat) := (List.range (n+1)).map level

private theorem present {i n : Nat} (le : i ≤ n) : level i ∈ family n :=
  List.mem_map_of_mem level (List.mem_range.mpr (by omega))

private theorem append_last (ds prior : List Record) (d : Record) :
    checkDefs prior (ds ++ [d]) = true ↔
      checkDefs prior ds = true ∧ RecordOK (prior ++ ds) d := by
  induction ds generalizing prior with
  | nil => simp [checkDefs]
  | cons head rest ih =>
    rw [List.cons_append,checkDefs,Bool.and_eq_true,ih,checkDefs,
      Bool.and_eq_true,List.append_assoc,and_assoc]
    rfl

private theorem ordered (n : Nat) : checkDefs [] (family n) = true := by
  induction n with
  | zero => decide +kernel
  | succ n ih =>
    rw [show family (n+1) = family n ++ [level (n+1)] by
      unfold family
      rw [List.range_succ (n+1),List.map_append,List.map_singleton]]
    have seen : label n ∈ (family n).map Record.name :=
      List.mem_map_of_mem Record.name (present (Nat.le_refl n))
    apply (append_last ..).mpr
    exact ⟨ih,by simp [RecordOK,level,Known]; exact List.mem_map.mp seen⟩

theorem valid (n : Nat) : Definitions (family n) := by
  refine ⟨?_,(checkDefs_iff ..).mp (ordered n)⟩
  rw [family,List.map_map,List.Nodup,List.pairwise_map]
  apply (List.nodup_range _).imp
  intro i j ne eq
  have lengths := congrArg String.length eq
  simp [Function.comp,level,label] at lengths
  exact ne lengths

theorem level_width {i n : Nat} (le : i ≤ n) :
    Width (family n) (.tag (label i)) (2^i) := by
  induction i with
  | zero =>
    exact .record (present le) rfl (.cons .scalar .nil)
  | succ i ih =>
    have prior := ih (by omega)
    have parts : Span (family n) (level (i+1)).fields (2^i + (2^i + 0)) :=
      .cons prior (.cons prior .nil)
    rw [Nat.pow_succ, Nat.mul_two]
    exact .record (present le) rfl parts

theorem family_iff (n limit : Nat) :
    check (family n) limit = true ↔ 4 * 2^n ≤ limit := by
  rw [check_iff (valid n)]
  constructor
  · intro fit
    obtain ⟨w,size,bound⟩ := fit _ (present (Nat.le_refl n))
    rw [size.unique (valid n) (level_width (Nat.le_refl n))] at bound
    exact bound
  · intro bound d hit
    obtain ⟨i,mem,rfl⟩ := List.mem_map.mp hit
    have le : i ≤ n := Nat.le_of_lt_succ (List.mem_range.mp mem)
    exact ⟨_,level_width le,Nat.le_trans
      (Nat.mul_le_mul_left 4 (Nat.pow_le_pow_right (by decide) le)) bound⟩

theorem boundary :
    check (family 60) ptrdiffMax = true ∧ check (family 61) ptrdiffMax = false := by
  rw [Bool.eq_false_iff,Ne,family_iff,family_iff]
  decide +kernel

theorem sharp (k : Nat) :
    (RecordFamily.Budget (family 60) (.tag (label 60)) (2^60) RecordContexts.full k ↔ 2 ≤ k) ∧
    (RecordFamily.Budget (family 60) (.tag (label 60)) (2^60) RecordContexts.status k ↔ 8 ≤ k) :=
  RecordFamily.sharp (valid 60) (level_width (Nat.le_refl 60))

theorem three_hundred :
    RecordContexts.Budget 300 RecordContexts.full 1 ∧
    RecordContexts.Budget 300 RecordContexts.status 2 ∧
    ¬ RecordContexts.Budget 300 RecordContexts.status 1 := by
  rw [RecordContexts.full_iff,RecordContexts.status_iff,RecordContexts.status_iff]
  decide +kernel

#print axioms sharp
#print axioms three_hundred
#print axioms unused
#print axioms family_iff
#print axioms boundary

end AbiLean.RecordSizeControls
