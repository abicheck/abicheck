import AbiLean.ApiVariants.Inheritance
import AbiLean.ApiVariants.Virtuals
import AbiLean.ApiVariants.Instantiation
import AbiLean.ApiVariants.Conversions
import AbiLean.ApiVariants.CtorContract
import AbiLean.ApiVariants.CtorInit
import AbiLean.ApiVariants.RecordTriviality
import AbiLean.ApiVariants.RecordNames
import AbiLean.ApiVariants.BitUnits
import AbiLean.ApiBasis
import AbiLean.ApiVariants.Objects
import AbiLean.ApiVariants.Scope

/-!
# The scheduled instances

`abiforge.model.api_variants.schedule` lists the instances; this file computes
the outcomes of each. A row whose type is `-` carries the basis edit named in
the next column into another scope or standard, and by
`scope_keeps_outcome` takes its outcomes from the basis row. The standards in
which the language itself decides otherwise are `Case.standard`.
-/
namespace AbiLean.ApiVariants
open AbiLean.ApiBasis (OldClient Rebuilt)

def parse (line : String) : Option Case :=
  match line.splitOn "," with
  | c :: t :: n :: p :: x :: s :: d :: _ => some ⟨c, t, n, p, x, s, d⟩
  | _ => none

/-- Where a standard gives the basis edit another outcome than its row has. -/
def Case.standard (_ : Case) (o : Outcome) : Outcome := o

def Case.carried (c : Case) : Option Outcome :=
  (AbiLean.ApiBasis.rows.find? fun r => r.cls = c.cls && r.edit = c.newType).map
    -- A program may hold a copy of the library's object, made by the linker, or
    -- find it aligned by luck: a run need not show what changed in the library's.
    fun r => c.standard
      { old := r.old, rebuilt := r.rebuilt, shown := c.construct ≠ "variable" }

def Case.outcome (c : Case) : Option Outcome := do
  if c.type = "-" then c.carried
  else
    let bare ← namedIn c.cxx c.type
    let other ← if c.newType = "-" then some bare else namedIn c.cxx c.newType
    if c.construct = "struct" || c.construct = "union" then
      match BitUnits.edit c.edit with
      | some (x,y) => some (BitUnits.outcome x y)
      | none =>
        match c.edit with
        | "record_triviality_change" =>
          if c.cxx then some (c.recordTriviality bare) else none
        | "member_access_change" =>
          if c.cxx then
            some (RecordNames.observe false bare RecordNames.exposed RecordNames.hidden)
          else none
        | "pointee_rename" =>
          some (RecordNames.observe true bare RecordNames.exposed RecordNames.renamed)
        | _ => c.record bare other
    else
      let a ← place c.position bare
      let b ← place c.position other
      match c.construct with
      | "function" | "method" | "special_member" | "inline_function"
      | "operator_function" | "hidden_friend" =>
        if c.edit = "ctor_first_added" then some c.firstCtor
        else if c.edit = "ctor_defaulted" || c.edit = "initializer_list_ctor_added" then c.ctorInit a
        else if c.edit = "ctor_noexcept_change" || c.edit = "ctor_access_narrowed" then c.ctorContract a
        else if c.construct = "special_member" && c.edit.startsWith "conversion_" then c.conversion a b
        else c.callable a b
      | "variable" | "static_member" => c.object a b
      | "typedef" => c.typedef a b
      | "callback" => c.callback a b
      | "template" => c.instantiation a
      | "inheritance" => c.inheritance a
      | "class_virtual" => c.virtuals a b
      | "header_constant" => if c.edit = "macro_value_changed" then some copied else none
      | _ => none
where
  /-- A macro is text the client compiled ([cpp.replace]): the program keeps the
  old value and a rebuilt one has the new, whatever the type. -/
  copied : Outcome := { old := .keeps, rebuilt := .differs }

/-- The row with its outcomes; empty ones for a case no rule covers. -/
def answer (line : String) : Option String := do
  let c ← parse line
  let key := String.intercalate ","
    [c.cls, c.type, c.newType, c.position, c.context, c.spelling, c.std]
  return key ++ match c.outcome with
    | none => ",,,,"
    | some o =>
      s!",{o.old.text},{o.rebuilt.text},{if o.shown then "yes" else "may"},{o.others}"

end AbiLean.ApiVariants
