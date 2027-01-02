/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ApiVariants.Callable

/-!
# Constructor access and exception specifications

The generated class has a single int field and no bases. Both releases define
the constructor out of line with the same body. In particular the callback
supplied by this client returns normally. The model does not cover an exception
escaping a callback or an arbitrary user-defined conversion.
-/
namespace AbiLean.ApiVariants
namespace CtorContract
open AbiLean.ApiBasis (Rebuilt oldClient keeps_iff)

/-- Itanium C++ ABI §5.1.4.3, complete object and base object constructors. -/
inductive Entry where
  | C1 | C2
  deriving DecidableEq

structure Decl where
  scope : String
  arg : Ty
  accessible : Bool := true
  quiet : Bool := false

/-- Neither access nor the exception specification is part of this external
name. The client constructs a complete object, so it needs C1. -/
def importOf (e : Entry) (d : Decl) :=
  ((d.scope, e, d.arg.param, Ty.int),
    assignAll { gp := 1 } [("a", d.arg), ("k", Ty.int)])

/-- SysV reserves RDI for this. There is no VTT or hidden result pointer.
C1 and C2 both retain their symbol and argument locations, independently
of whether the linker coalesces the two definitions. -/
theorem entry_kept (e : Entry) (d : Decl) (access quiet : Bool) :
    oldClient [importOf e d]
      [importOf e { d with accessible := access, quiet }] = .keeps := by
  apply (keeps_iff _ _).mpr
  intro n h
  cases List.mem_singleton.mp h
  simp [AbiLean.ApiBasis.bind, importOf]

/-- [expr.unary.noexcept]: the full expression includes initializing the
parameters. For this type inventory the only potentially throwing copy
is VOwner's, directly or through VPack. The probe supplies a named value
(or a cast to an rvalue reference), so constructing that local is outside
the expression. The constructed object's implicit destructor cannot throw. -/
def query (d : Decl) : Bool := d.quiet && d.arg.param.trivial

def observe (d next : Decl) : Outcome :=
  { old := oldClient [importOf .C1 d] [importOf .C1 next]
    rebuilt := if !next.accessible then .rejects
      else if query d != query next then .differs else .accepts }

/-- [class.access]: overload resolution still finds the constructor, but
the public client cannot use it after the access check. -/
theorem narrowed (d : Decl) :
    let next := { d with accessible := false }
    (observe d next).old = .keeps ∧ (observe d next).rebuilt = .rejects :=
  ⟨entry_kept .C1 d false d.quiet, rfl⟩

theorem gained (s : String) (a : Ty) :
    let d : Decl := { scope := s, arg := a }
    let outcome := observe d { d with quiet := true }
    outcome.old = .keeps ∧ (outcome.rebuilt = .differs ↔ a.param.trivial = true) := by
  exact ⟨entry_kept .C1 _ true true, by simp [observe, query]⟩

theorem owner_copy (s : String) :
    let t := Ty.cls "VOwner" (.cons .int .none) false false
    let read := fun a => query { scope := s, arg := a, quiet := true }
    read t = false ∧ read (.boxed t) = false ∧ read (.ptr t) = true := by
  exact ⟨rfl, rfl, rfl⟩

end CtorContract

def Case.ctorContract (c : Case) (a : Ty) : Option Outcome :=
  let d : CtorContract.Decl := { scope := c.context, arg := a }
  match c.edit with
  | "ctor_access_narrowed" => some (CtorContract.observe d { d with accessible := false })
  | "ctor_noexcept_change" => some (CtorContract.observe d { d with quiet := true })
  | _ => none

end AbiLean.ApiVariants
