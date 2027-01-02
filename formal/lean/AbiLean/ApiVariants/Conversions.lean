/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ApiVariants.Callable

/- One ordinary non-template conversion function, possibly a member of an
   explicitly instantiated class template. The class and const qualifier
   are fixed across the two releases. There is no other candidate converting
   this class to the requested type. -/
namespace AbiLean.ApiVariants
namespace Conversions

open AbiLean.ApiBasis (Library Rebuilt oldClient)

structure Decl where
  target : Ty
  implicitUse : Bool := true

/-- Itanium §5.1. A conversion function's target forms part of its name
    (`cv <type>`). Explicitness is absent. Both methods are const. -/
inductive Symbol where
  | raw
  | cv (target : Ty)
  deriving DecidableEq

def call (t : Ty) : Contract := contract [] t true false

def exports (d : Option Decl) : Library Symbol Contract :=
  (.raw, call .int) :: match d with
    | none => []
    | some f => [(.cv f.target, call f.target)]

/-- The old client calls raw, and copy-initializes a variable of the
    conversion's target type when a conversion was originally present.
    [over.match.conv] ignores explicit functions for this initialization.
    A new target can still be followed by a standard conversion, such as
    long to int, or bind a converted value to a const reference. -/
def rebuild (old new : Option Decl) : Rebuilt :=
  match old, new with
  | none, _ => .accepts
  | some _, none => .rejects
  | some a, some b =>
    if !b.implicitUse then .rejects else
      match readBack true b.target a.target with
      | none => .rejects
      | some true => .accepts
      | some false => .differs

def observe (old new : Option Decl) : Outcome :=
  { old := oldClient (exports old) (exports new)
    rebuilt := rebuild old new }

def publicOp (t : Ty) : Option Decl := some ⟨t,true⟩

theorem added (t : Ty) :
    (observe none (publicOp t)).old = .keeps ∧
    (observe none (publicOp t)).rebuilt = .accepts := by
  simp [observe, rebuild, oldClient, exports, publicOp, ApiBasis.serves, ApiBasis.bind]

theorem removed (t : Ty) :
    (observe (publicOp t) none).old = .breaks ∧
    (observe (publicOp t) none).rebuilt = .rejects := by
  simp [observe, rebuild, oldClient, exports, publicOp, ApiBasis.serves, ApiBasis.bind]

theorem explicit_added (t : Ty) :
    (observe (publicOp t) (some ⟨t,false⟩)).old = .keeps ∧
    (observe (publicOp t) (some ⟨t,false⟩)).rebuilt = .rejects := by
  simp [observe, rebuild, oldClient, exports, publicOp, ApiBasis.serves, ApiBasis.bind]

theorem retyped (a b : Ty) (changed : a ≠ b) :
    (observe (publicOp a) (publicOp b)).old = .breaks := by
  simp [observe, rebuild, oldClient, exports, publicOp, ApiBasis.serves, ApiBasis.bind,Ne.symm changed]

theorem retyped_accepts (a b : Ty) :
    (observe (publicOp a) (publicOp b)).rebuilt = .accepts ↔
      readBack true b a = some true := by
  simp only [observe,publicOp,rebuild]
  cases readBack true b a with
  | none => decide
  | some value => cases value <;> decide

end Conversions

open Conversions in
def Case.conversion (c : Case) (a b : Ty) : Option Outcome :=
  if c.cLinkage then none else
  match a with
  | .array .. => none
  | _ =>
    match c.edit with
    | "conversion_added" => some (observe none (publicOp a))
    | "conversion_removed" => some (observe (publicOp a) none)
    | "conversion_explicit_added" => some (observe (publicOp a) (some ⟨a,false⟩))
    | "conversion_retyped" => some (observe (publicOp a) (publicOp b))
    | _ => none

end AbiLean.ApiVariants
