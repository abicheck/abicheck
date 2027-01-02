/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ApiVariants.Callable
import AbiLean.ApiBasis.Class

/-!
# Defaulted and list constructors over a typed VItem

The input to the default member initializer is produced by the same function
in both releases. In the list edit both arguments are VItem prvalues. The
existing constructor binds them to const references and the new one takes
an initializer_list of exactly that object type. Neither overload requires a
conversion of the field inside VItem.
-/
namespace AbiLean.ApiVariants

namespace CtorInit

def item (a : Ty) : Ty := .cls "VItem" (.cons a .none) true false

/-- The typed boundary left in place by each edit: v_input for the
default member initializer, or the two-reference constructor. -/
def retained (defaulting : Bool) (a : Ty) : Fn :=
  if defaulting then { name := "v_input", params := [], result := some (item a) }
  else
    let ref := Ty.ref (.const (item a))
    { name := "C1", scope := "VInit", object := true, result := some .void,
      params := [⟨"a", ref, none⟩, ⟨"b", ref, none⟩] }

def input (defaulting : Bool) (a : Ty) :=
  let f := retained defaulting a
  AbiLean.ApiBasis.oldClient [(f.sym, f.contract)] (exported [f])

/-- The item may return in registers or via caller storage. Both the
producer and the consumer retain its exact type. We can therefore
use its nominal identity in the overload and entry-point model below. -/
theorem input_keeps (d : Bool) (a : Ty) : input d a = .keeps := by
  unfold input
  rw [AbiLean.ApiBasis.keeps_iff]
  cases d <;> simp [exported, retained, AbiLean.ApiBasis.bind]

open AbiLean.ApiBasis

private def ctor (params : List AbiLean.ApiBasis.Ty) (value : Int) : Member :=
  { role := .ctor
    fn := { scope := ["VInit"], name := "VInit", params, ret := .void,
            member := true, value } }

private def header (members : List Member) : Header :=
  { classes := [{ name := "VInit", members }] }

/-- [dcl.fct.def.default]. No explicit instantiation of the new inline
constructor is requested, even for the class-template specialization. -/
def defaulted : ClassEdit :=
  let f := ctor [] 1
  let g := { f with origin := .defaulted, fn := { f.fn with placement := .client } }
  ⟨"ctor_defaulted", "VInit", header [f], header [g], [.var "VInit" .direct []]⟩

/-- [over.match.list]. Both items pass their field test. The list
constructor adds four to the ordinary constructor's sum. -/
def listAdded : ClassEdit :=
  let ref := AbiLean.ApiBasis.Ty.ref (.const (.named "VItem"))
  let f := ctor [ref, ref] 2
  let g := { ctor [.named "std::initializer_list<VItem>"] 6 with list := some (.named "VItem") }
  let arg : Arg := { ty := .named "VItem" }
  ⟨"initializer_list_ctor_added", "VInit", header [f], header [f, g],
    [.var "VInit" .list [arg, arg]]⟩

theorem defaulted_loses_entry :
    defaulted.wellFormed = true ∧ defaulted.row.old = .breaks ∧
      defaulted.row.rebuilt = .accepts := by decide

theorem list_changes_choice :
    listAdded.wellFormed = true ∧ listAdded.row.old = .keeps ∧
      listAdded.row.rebuilt = .differs := by decide

end CtorInit

def Case.ctorInit (c : Case) (a : Ty) : Option Outcome := do
  let e ← match c.edit with
    | "ctor_defaulted" => some CtorInit.defaulted
    | "initializer_list_ctor_added" => some CtorInit.listAdded
    | _ => none
  guard (CtorInit.input (c.edit = "ctor_defaulted") a = .keeps)
  return { old := e.row.old, rebuilt := e.row.rebuilt }

theorem ctorInit_independent (c : Case) (a b : Ty) :
    c.ctorInit a = c.ctorInit b := by
  simp [Case.ctorInit, CtorInit.input_keeps]

end AbiLean.ApiVariants
