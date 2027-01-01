/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SourceProjection

/-! The shared C17/C++17 fragment uses named, previously defined records,
positional initializers, and an optional object in each of two scopes. -/
namespace AbiLean.HeaderSyntax

inductive Ty where
  | scalar
  | tag (name : String)
  deriving Repr, DecidableEq

abbrev Field := Ty × String

structure Record where
  name : String
  fields : List Field
  deriving Repr, DecidableEq

inductive Init where
  | num (n : Nat)
  | brace (xs : List Init)
  deriving Repr

structure Obj where
  ty : Ty
  name : String
  init : Init
  deriving Repr

structure Header where
  defs : List Record
  globalObj : Option Obj
  localObj : Option Obj
  deriving Repr

def number (s : String) : Option Nat := do
  let n ← s.toNat?
  if toString n = s then some n else none

end AbiLean.HeaderSyntax
