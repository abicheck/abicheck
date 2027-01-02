import AbiLean.ApiVariants.Record

/-!
# Variables, static members, typedefs and callbacks of any type

A variable's symbol says nothing about its type. A typedef is in no binary: an
edit of it is an edit of the declarations that use it. In a callback the
library is the caller, so the contract is read the other way round.
-/
namespace AbiLean.ApiVariants
open AbiLean.ApiBasis (OldClient Rebuilt)

/-! ## Objects -/

/-- An object whose type changes from `a` to `b` under one symbol. -/
def retypedObject (cxx : Bool) (a b : Ty) : Outcome :=
  { old := if a.meaning = b.meaning then .keeps else .breaks
    shown := !loose a.meaning b.meaning
    rebuilt := match readBack cxx b a with
      | none => .rejects
      | some true => .accepts
      | some false => .differs }

/-- **An object's own const is in no symbol**: dropping it keeps every client,
for every type. -/
theorem object_lost_const (cxx : Bool) (t : Ty) :
    (retypedObject cxx (.const t) t).old = .keeps := by
  simp [retypedObject, Ty.meaning]

def gone : Outcome := { old := .breaks, rebuilt := .rejects }
def same : Outcome := { old := .keeps, rebuilt := .accepts }

def Case.object (c : Case) (a b : Ty) : Option Outcome :=
  match c.edit with
  | "variable_added" | "static_member_added" | "cv_change" => some same
  | "variable_removed" | "variable_renamed" | "visibility_change" | "static_member_removed" =>
    -- Reading a `nullptr_t` loads nothing, so the program may import nothing.
    some { gone with
      shown := a ≠ .nullp
      rebuilt := if a = .nullp && c.edit = "visibility_change" then .accepts else .rejects }
  | "static_member_access_narrowed" => some { old := .keeps, rebuilt := .rejects }
  | "retyped_same_size" | "size_grows" | "size_shrinks" | "static_member_retyped" =>
    some { retypedObject c.cxx a b with others := elsewhere a b }
  -- The client writes to it: into read-only memory, unless the linker copied
  -- the object into the program or it is initialized at run time.
  | "static_member_cv_change" => some { gone with shown := false }
  | _ => none

/-! ## Typedefs -/

/-- `int v_use(v_type a, int k);` with the typedef's target as the operand. -/
def user (c : Case) (a : Ty) : Fn :=
  { scope := if c.context = "class" || c.context = "class_template" then "" else c.context
    name := "v_use", params := [⟨"a", a, none⟩, k], cLinkage := c.cLinkage }

def Case.typedef (c : Case) (a b : Ty) : Option Outcome :=
  match c.edit with
  | "typedef_added" | "respelled" => some same
  | "typedef_removed" | "typedef_renamed" => some { old := .keeps, rebuilt := .rejects }
  | "retarget_size_change" | "retarget_same_size" =>
    some (retargeted c a b)
  | "retarget_pointee" => some (retargeted c (.ptr a) (.ptr b))
  | _ => none
where
  /-- The client initializes a `v_type` with a value of the type it knows. -/
  retargeted (c : Case) (a b : Ty) : Outcome :=
    { edited c.cxx (user c a) [user c b] with
      others := elsewhere a b
      rebuilt := match readBack c.cxx a b with
        | none => .rejects
        | some true => .accepts
        | some false => .differs }

/-- **A typedef-name is not in a symbol**: two typedefs of one type are one
declaration, for every type and scope. -/
theorem typedef_not_in_the_name (c : Case) (a b : Ty) (h : a = b) :
    (user c a).sym = (user c b).sym := by rw [h]

/-! ## Callbacks -/

/-- `typedef r (*v_callback)(ps);` as the library and the client compile it. -/
structure Hook where
  params : List (String × Ty)
  result : Ty := .int
  quiet : Bool := false
  deriving DecidableEq, Repr

def Hook.type (h : Hook) : Ty :=
  .hook (h.params.foldr (fun p t => .cons p.2.param t) .none) h.result h.quiet

def Hook.contract (h : Hook) : Contract :=
  ApiVariants.contract h.params h.result false false

/-- The client hands `v_run` a function of its own, of the old type. -/
def handedOver (c : Case) (old new : Hook) : Outcome :=
  let run (h : Hook) : Sym :=
    { name := "v_run", mangled := if c.cLinkage then none
        else some (c.context, [h.type], false, false, false) }
  let bound := run old = run new
  { old := if bound && old.contract = new.contract then .keeps else .breaks
    -- The client's function reads what the new library passes, and the library
    -- what that function returns.
    shown := !(bound && mayRead old.contract new.contract &&
      sameResult new.contract old.contract)
    rebuilt := if (init c.cxx old.type new.type).isSome then .accepts else .rejects }

theorem same_hook_keeps (c : Case) (h : Hook) : (handedOver c h h).old = .keeps := by
  simp [handedOver]

/-- **Every C++ edit of a callback's type rejects the old source**, unless the new
type is the old one without `noexcept`. -/
theorem other_hook_rejects (c : Case) (cpp : c.cxx = true) (old new : Hook) (o : old.quiet = false)
    (ne : new.type ≠ old.type) : (handedOver c old new).rebuilt = .rejects := by
  have h : old.type ≠ new.type := fun e => ne e.symm
  have none' : init c.cxx old.type new.type = none := by
    unfold init
    rw [if_neg h]
    cases q : new.quiet <;> simp [Hook.type, o, q, cpp]
  simp [handedOver, none']

def Case.callback (c : Case) (a b : Ty) : Option Outcome :=
  let both : Hook := { params := [("a", a), ("k", .int)] }
  let bare : Hook := { params := [("k", .int)] }
  match c.edit with
  | "callback_param_added" =>
    some (handedOver c bare { params := [("k", .int), ("a", a)] })
  | "callback_param_removed" => some (handedOver c both bare)
  | "callback_param_retyped" =>
    some { handedOver c both { both with params := [("a", b), ("k", .int)] } with
      others := elsewhere a b }
  | "callback_param_pointee_cv" =>
    some (handedOver c { both with params := [("a", .ptr a), ("k", .int)] }
      { both with params := [("a", .ptr (.const a)), ("k", .int)] })
  | "callback_return_changed" =>
    some { handedOver c { bare with result := a } { bare with result := b } with
      others := elsewhere a b }
  | "callback_noexcept_change" => some (handedOver c both { both with quiet := true })
  | "callback_typedef_added" => some same
  | "callback_typedef_removed" => some { old := .keeps, rebuilt := .rejects }
  | _ => none

end AbiLean.ApiVariants
