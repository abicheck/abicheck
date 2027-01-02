/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PackIndexing

/- C++17 [except.spec], [expr.unary.noexcept]. Non-virtual D::~D with
   an empty body, no dynamic exception lists, no escaping exception.
   Only the declaration changes. The linked caller has already compiled
   its noexcept expression. The rebuilt caller queries it again. -/
namespace AbiLean.ApiVariants.DtorSpec

inductive Spelling where
  | implicitSpec | plain | literal (value : Bool)
  deriving DecidableEq, Repr

open Spelling

def quiet (subobjects : List Bool) : Spelling → Bool
  | implicitSpec => subobjects.all id
  | plain => true
  | literal b => b

def diagnostic (a b : Bool) : List String :=
  if a = b then ["NO_CHANGE"] else
  if a then ["COMPATIBLE_WITH_RISK", "func_noexcept_removed", "~D",
    "noexcept specifier removed: ~D"]
  else ["COMPATIBLE", "func_noexcept_added", "~D", "noexcept specifier added: ~D"]

def report (ms : List Bool) (x y : Spelling) :=
  diagnostic (quiet ms x) (quiet ms y)

def representative (a b : Bool) : Spelling × Spelling :=
  if a = b then (plain, plain) else (literal a, literal b)

def basis := [(plain, plain), (literal true, literal false), (literal false, literal true)]

theorem normalize (a b : Bool) :
    let p := representative a b
    p ∈ basis ∧ report [] p.1 p.2 = diagnostic a b ∧
      (quiet [] p.1 != quiet [] p.2) = (a != b) := by
  cases a <;> cases b <;> decide

/-- Preserve the complete change report and whether recompilation changes
    the query. The absolute constant in the unchanged client is not part
    of a comparison report. -/
theorem preserves (ms : List Bool) (x y : Spelling) :
    let p := representative (quiet ms x) (quiet ms y)
    p ∈ basis ∧ report [] p.1 p.2 = report ms x y ∧
      (quiet [] p.1 != quiet [] p.2) = (quiet ms x != quiet ms y) :=
  normalize _ _

theorem minimum (s : List (Spelling × Spelling))
    (h : ∀ x y, report [] x y ∈ s.map (fun p => report [] p.1 p.2)) : 3 ≤ s.length := by
  let rows := basis.map (fun p => report [] p.1 p.2)
  have sub : rows ⊆ s.map (fun p => report [] p.1 p.2) := by
    intro r hr
    obtain ⟨⟨x,y⟩,_,rfl⟩ := List.mem_map.mp hr
    exact h x y
  have bound := PackIndexing.required_length _ _ (by decide : rows.Nodup) sub
  simp only [List.length_map] at bound
  exact bound

theorem both_needed :
    (¬ ∃ f : Bool → List String, ∀ a b, f a = diagnostic a b) ∧
    (¬ ∃ f : Bool → List String, ∀ a b, f b = diagnostic a b) := by
  constructor
  · rintro ⟨_,h⟩
    exact (by decide : diagnostic true true ≠ diagnostic true false)
      ((h true true).symm.trans (h true false))
  · rintro ⟨_,h⟩
    exact (by decide : diagnostic false false ≠ diagnostic true false)
      ((h false false).symm.trans (h true false))

def text : Spelling → String
  | implicitSpec => "-"
  | plain => "noexcept"
  | literal b => s!"noexcept({b})"

def exportRows : IO Unit := do
  let specs := [implicitSpec, plain, literal true, literal false]
  for x in specs do
    for y in specs do
      let p := representative (quiet [] x) (quiet [] y)
      IO.println (String.intercalate "\t" ([text x, text y, text p.1, text p.2,
        toString (quiet [] x), toString (quiet [] y)] ++ report [] p.1 p.2))

end AbiLean.ApiVariants.DtorSpec
