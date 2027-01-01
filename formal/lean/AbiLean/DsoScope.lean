/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoCertificate

/-!
# Ordered file search and versioned symbol interposition

The inputs describe a closed, finite search. Directory entries are already
in probe order. Files in the global prefix are already loaded, in binding
order, before the one mandatory dependency. Neither order has a fixed bound.
The client does not define the requested symbol. Each object has one strong,
default-visibility, versioned export and no dependencies of its own.
-/
namespace AbiLean.DsoScope
open DsoLoad DsoTables DsoCall DsoProjection

abbrev Entry := Bytes × Bytes

structure Scope where
  entries : List Entry
  earlier : List Bytes
  deriving Repr

structure Object where
  raw : Bytes
  image : Image
  sym : Export
  deriving DecidableEq, Repr

/-- Distinguish rejection by the loader from an image outside the profile. -/
inductive Link where
  | absent
  | version
  | symbol
  | bound (c : Image) (n : Need) (winner : Object)
  deriving DecidableEq, Repr

inductive Reply where
  | absent
  | version
  | symbol
  | returned (provider : Bytes) (slot : Nat) (obs : Observation)
  deriving DecidableEq, Repr

section Search
variable {α : Type} (p : α → Prop) [DecidablePred p]

def pick : List α → Option α
  | [] => none
  | x :: xs => if p x then some x else pick xs

/-- Positional specification. The suffix is immaterial, including other
matches. No element in the prefix can satisfy the predicate. -/
def First (xs : List α) (x : α) : Prop :=
  ∃ pre post, xs = pre ++ x :: post ∧ (∀ y ∈ pre, ¬ p y) ∧ p x

theorem pick_none (xs : List α) : pick p xs = none ↔ ∀ y ∈ xs, ¬ p y := by
  induction xs with
  | nil => simp [pick]
  | cons x xs ih =>
    by_cases h : p x <;> simp [pick,h,ih]

theorem pick_some (xs : List α) (x : α) : pick p xs = some x ↔ First p xs x := by
  constructor
  · induction xs with
    | nil => simp [pick]
    | cons a xs ih =>
      rw [pick]
      split
      · rename_i h
        intro eq
        cases eq
        exact ⟨[],xs,rfl,by simp,h⟩
      · rename_i h
        intro eq
        obtain ⟨pre,post,rfl,skip,ok⟩ := ih eq
        refine ⟨a::pre,post,rfl,?_,ok⟩
        simpa using And.intro h skip
  · rintro ⟨pre,post,rfl,skip,ok⟩
    induction pre with
    | nil => simp [pick,ok]
    | cons a pre ih =>
      rw [List.cons_append,pick,if_neg (skip a (by simp))]
      exact ih (fun y mem => skip y (List.mem_cons_of_mem _ mem))

omit [DecidablePred p] in
theorem First.member {xs : List α} {x : α} (h : First p xs x) : x ∈ xs := by
  obtain ⟨pre,post,rfl,_⟩ := h
  simp

end Search

def fileMatch (n : Need) (f : Entry) : Prop := f.1 = n.library
def exports (n : Need) (d : Object) : Prop := d.sym.name = n.name ∧ d.sym.version = n.version

instance (n : Need) : DecidablePred (fileMatch n) := fun _ => by unfold fileMatch; infer_instance
instance (n : Need) : DecidablePred (exports n) := fun _ => by unfold exports; infer_instance

def decode (raw : Bytes) : Option Object :=
  (offer raw).map fun pair => ⟨raw,pair.1,pair.2⟩

/-- A preloaded object that itself satisfies DT_NEEDED by SONAME would
require object reuse. Exclude that case before searching the directories. -/
def globals (n : Need) : List Bytes → Option (List Object)
  | [] => some []
  | raw :: xs => do
    let d ← decode raw
    guard (d.sym.library ≠ n.library)
    let rest ← globals n xs
    return d :: rest

def bindSymbol (c : Image) (n : Need) (ds : List Object) : Link :=
  match pick (exports n) ds with
  | none => .symbol
  | some w => .bound c n w

def load (c : Image) (n : Need) (ds : List Object) (entries : List Entry) : Option Link :=
  match pick (fileMatch n) entries with
  | none => some .absent
  | some f => do
    let d ← decode f.2
    guard (d.sym.library = n.library)
    if d.sym.version = n.version then return bindSymbol c n (ds ++ [d])
    else return .version

def link (app : Bytes) (scope : Scope) : Option Link := do
  let (c,n) ← request app
  let ds ← globals n scope.earlier
  load c n ds scope.entries

def finish : Link → Option Reply
  | .absent => some .absent
  | .version => some .version
  | .symbol => some .symbol
  | .bound c n w =>
    (check c.rx w.image.rx n.got w.sym.value w.sym.size).map (.returned w.raw n.got)

def inspect (app : Bytes) (scope : Scope) : Option Reply :=
  (link app scope).bind finish

end AbiLean.DsoScope
