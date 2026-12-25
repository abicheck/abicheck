import AbiLean.ApiVariants.Types

/-!
# Functions, members and constructors with an operand of any type

The Itanium C++ ABI name (5.1) holds the scope, the name, the parameter types
and the qualifiers of a member function; a C name holds nothing. What the name
leaves out is the `Contract`: the register or stack slot of every value and
what its bits mean. An old client keeps running iff its symbol is still there
with the same contract.
-/
namespace AbiLean.ApiVariants
open AbiLean.ApiBasis (OldClient Rebuilt Library oldClient)

inductive Home where
  /-- The library exports it. -/
  | library
  /-- Inline: every program has a copy of its own. -/
  | client
  /-- Declared, and defined nowhere a program can link to. -/
  | nowhere
  deriving DecidableEq, Repr

structure Param where
  /-- What the argument is for; a new name or place does not change it. -/
  role : String
  type : Ty
  /-- The value of a default argument. -/
  default : Option Nat := none
  deriving DecidableEq, Repr

structure Fn where
  scope : String := ""
  name : String
  params : List Param
  /-- `none`: an `int` that says what arrived. -/
  result : Option Ty := none
  constQual : Bool := false
  refQual : Bool := false
  quiet : Bool := false
  /-- An object pointer is passed. -/
  object : Bool := false
  home : Home := .library
  /-- Public and not deleted. -/
  usable : Bool := true
  cLinkage : Bool := false
  ellipsis : Bool := false
  /-- `T x = {a, b}` may use it: no `explicit`. -/
  converts : Bool := true
  deriving DecidableEq, Repr

structure Sym where
  name : String
  /-- Everything only a C++ name holds. -/
  mangled : Option (String × List Ty × Bool × Bool × Bool)
  deriving DecidableEq, Repr

def Fn.sym (f : Fn) : Sym :=
  { name := f.name
    mangled := if f.cLinkage then none
      else some (f.scope, f.params.map (·.type.param), f.constQual, f.refQual, f.ellipsis) }

/-! ## Where the values travel -/

inductive Loc where
  | gp (index : Nat) | sse (index : Nat) | stack (offset : Nat) | x87
  deriving DecidableEq, Repr

structure Regs where
  gp : Nat := 0
  sse : Nat := 0
  stack : Nat := 0

open AbiLean.Layout (alignUp) in
/-- psABI 3.2.3: classes take the next free registers, the rest is memory. An
x87 value and a class that does not fit go to the stack. -/
def assign (u : Regs) : Pass → List Loc × Regs
  | .reference => ([.gp u.gp], { u with gp := u.gp + 1 })
  | .memory size align =>
    let at' := alignUp u.stack (max 8 align)
    ([.stack at'], { u with stack := at' + alignUp size 8 })
  | .registers cs =>
    if cs.contains .x87 then
      let at' := alignUp u.stack 16
      ([.stack at'], { u with stack := at' + 16 })
    else cs.foldl (fun (locs, u) c => match c with
      | .sse => (locs ++ [.sse u.sse], { u with sse := u.sse + 1 })
      | _ => (locs ++ [.gp u.gp], { u with gp := u.gp + 1 })) ([], u)

def assignAll : Regs → List (String × Ty) → List (String × List Loc × Ty)
  | _, [] => []
  | u, (role, t) :: rest =>
    let (locs, u) := assign u t.param.pass
    (role, locs, t.param.meaning) :: assignAll u rest

/-- The result's registers, or `none`: the caller passes a place for it. -/
def returned (t : Ty) : Option (List Loc) :=
  match t.pass with
  | .reference | .memory .. => none
  | .registers cs => some (cs.foldl (fun (out, g, s) c => match c with
      | .sse => (out ++ [Loc.sse s], g, s + 1)
      | .x87 => (out ++ [Loc.x87], g, s)
      | .integer => (out ++ [Loc.gp g], g + 1, s)) ([], 0, 0)).1

structure Contract where
  args : List (String × List Loc × Ty)
  result : Option (List Loc) × Ty
  /-- A variadic callee reads how many SSE registers hold arguments. -/
  ellipsis : Bool
  deriving DecidableEq, Repr

def contract (params : List (String × Ty)) (result : Ty) (object ellipsis : Bool) : Contract :=
  let hidden := (returned result).isNone
  { args := assignAll { gp := (if hidden then 1 else 0) + (if object then 1 else 0) } params
    result := (returned result, result.meaning)
    ellipsis }

def Fn.contract (f : Fn) : Contract :=
  ApiVariants.contract (f.params.map fun p => (p.role, p.type)) (f.result.getD .int)
    f.object f.ellipsis

def exported (fs : List Fn) : Library Sym Contract :=
  (fs.filter fun f => f.home = .library).map fun f => (f.sym, f.contract)

/-- Everything `reader` takes is where `writer` put it, and may read right. What
was never sent is whatever the register held, so no run need show it. -/
def mayRead (reader writer : Contract) : Bool :=
  reader.result.1.isNone = writer.result.1.isNone &&
  reader.args.all fun (role, locs, t) =>
    t = .nullp || writer.args.all fun (r, l, u) =>
      r ≠ role || (l.take locs.length = locs.take l.length && loose u t)

/-- The caller finds in the result registers what may be the value it expects:
the low half of a wider integer is one. -/
def sameResult (reader writer : Contract) : Bool :=
  loose reader.result.2 writer.result.2 && match reader.result.1, writer.result.1 with
    | some l, some m => l.take m.length = m.take l.length
    | none, none => true
    | _, _ => false

/-! ## The rebuilt client -/

/-- Calls with one argument for each of the old parameters, declared with the
old types. `none`: ill-formed; `some false`: another result. -/
def Fn.accepts (cxx : Bool) (f : Fn) (given : List (String × Ty)) : Option Bool :=
  if given.length ≤ f.params.length &&
      (f.params.drop given.length).all fun p => p.default.isSome then
    ((given.zip f.params).mapM fun (x : (String × Ty) × Param) =>
      (convert cxx x.1.2 x.2.type.param).map fun same => same && x.1.1 = x.2.role).map (·.all id)
  else none

/-- The client of an edit calls `f`, leaves out its defaulted arguments and
keeps the result in a variable of the old type. `onConst`: on a const object;
`bare`: on none. -/
def rebuiltCall (cxx : Bool) (f : Fn) (onConst bare : Bool) (new : List Fn) : Rebuilt :=
  let given := (f.params.filter fun p => p.default.isNone).map fun p => (p.role, p.type)
  match new.find? fun g => g.name = f.name && (g.accepts cxx given).isSome with
  | none => .rejects
  | some g =>
    if !g.usable || g.home = .nowhere || (f.converts && !g.converts) || (onConst && !g.constQual) ||
        (bare && g.object) then .rejects
    else match g.accepts cxx given, readBack cxx (g.result.getD .int) (f.result.getD .int) with
      | some same, some kept =>
        let defaults (h : Fn) := h.params.filterMap (·.default)
        if same && kept && (defaults f = [] || defaults f = defaults g) then .accepts
        else .differs
      | _, _ => .rejects

/-- The outcomes of replacing the declaration `f` by `new` for a client that
calls `f`. -/
def edited (cxx : Bool) (f : Fn) (new : List Fn) : Outcome :=
  let needs := if f.home = .library then [(f.sym, f.contract)] else []
  let found := AbiLean.ApiBasis.bind (exported new) f.sym
  { old := oldClient needs (exported new)
    shown := match found with
      | none => true
      | some c => !(mayRead c f.contract && sameResult f.contract c)
    rebuilt := rebuiltCall cxx f (f.constQual && f.object) (!f.object) new }

/-- The type a client writes to keep the function in a pointer. -/
def Fn.type (f : Fn) : List Ty × Ty × Bool × Bool × Bool :=
  (f.params.map (·.type.param), f.result.getD .int, f.constQual, f.refQual, f.ellipsis)

/-- What a client sees that does more than call the function: one that keeps
its address in a pointer of the old type no longer compiles. -/
def otherUses (a b : Ty) (f : Fn) (new : List Fn) : String :=
  if elsewhere a b = "breaks" then "breaks"
  else if new.any fun g => g.name = f.name && g.type = f.type then "accepts" else "rejects"

/-! ## Rules for every operand type -/

theorem same_sym_and_contract_keeps (cxx : Bool) (f g : Fn) (placed : g.home = .library)
    (sym : g.sym = f.sym) (same : g.contract = f.contract) :
    (edited cxx f [g]).old = .keeps := by
  simp only [edited]
  split
  · apply (AbiLean.ApiBasis.keeps_iff _ _).mpr
    intro n hn
    cases List.mem_singleton.mp hn
    simp [exported, placed, AbiLean.ApiBasis.bind, sym, same]
  · simp [oldClient]

/-- **Every C++ parameter edit breaks an old client**, whatever the operand:
the types are in the name. -/
theorem parameter_types_in_the_name (cxx : Bool) (f g : Fn) (lib : f.home = .library)
    (mangled : f.cLinkage = false)
    (ne : g.params.map (·.type.param) ≠ f.params.map (·.type.param)) :
    (edited cxx f [g]).old = .breaks := by
  simp only [edited, lib, if_true]
  apply AbiLean.ApiBasis.missing_symbol_breaks _ _ (f.sym, f.contract)
    (List.mem_singleton.mpr rfl)
  have : g.sym ≠ f.sym := by
    intro h
    have := congrArg Sym.mangled h
    cases hg : g.cLinkage <;> simp [Fn.sym, mangled, hg] at this
    exact ne this.2.1
  by_cases h : g.home = .library <;> simp [exported, h, AbiLean.ApiBasis.bind, this]

/-- **A result type is not in the name.** The edit breaks iff the result is
read from another place or means something else. -/
theorem result_type_not_in_the_name (f : Fn) (t : Ty) :
    { f with result := some t }.sym = f.sym := rfl

theorem same_result_keeps (cxx : Bool) (f : Fn) (t u : Ty) (placed : f.home = .library)
    (returns : returned t = returned u) (means : t.meaning = u.meaning) :
    (edited cxx { f with result := some t } [{ f with result := some u }]).old = .keeps :=
  same_sym_and_contract_keeps cxx _ _ placed rfl (by
    simp [Fn.contract, contract, returns, means])

/-- **Const of a returned pointee** changes nothing an old client sees, for
every operand type. -/
theorem result_pointee_const_keeps (cxx : Bool) (f : Fn) (t : Ty) (placed : f.home = .library) :
    (edited cxx { f with result := some (.ptr t) } [{ f with result := some (.ptr (.const t)) }]).old = .keeps :=
  same_result_keeps cxx f _ _ placed rfl rfl

/-- **A parameter's own const** is in neither the name nor the contract. -/
theorem parameter_const_same_name (f : Fn) (role : String) (t : Ty) (h : t.param = t) :
    { f with params := [⟨role, .const t, none⟩] }.sym =
      { f with params := [⟨role, t, none⟩] }.sym := by
  simp only [Fn.sym, List.map_cons, List.map_nil, h]; rfl

/-! ## The scheduled edits -/

def k : Param := ⟨"k", .int, none⟩

/-- What the operand parameter `a` and its new type make of each edit. -/
def shared (a b : Ty) (base : Fn) : String → Option (List Fn × List Fn)
  | "added" => some ([one [k]], [one [k], { one [⟨"a", a, none⟩, k] with name := "v_more" }])
  | "removed" => some ([one [⟨"a", a, none⟩, k]], [])
  | "renamed" => some ([one [⟨"a", a, none⟩, k]],
      [{ one [⟨"a", a, none⟩, k] with name := "v_called" }])
  | "overload_added" => some ([one [k]], [one [k], one [⟨"a", a, none⟩, k]])
  | "overload_removed" => some ([one [⟨"a", a, none⟩, k], one [k]], [one [k]])
  | "param_added" => some ([one [k]], [one [k, ⟨"a", a, none⟩]])
  | "param_added_defaulted" => some ([one [k]], [one [k, ⟨"a", a, some 0⟩]])
  | "param_removed" => some ([one [⟨"a", a, none⟩, k]], [one [k]])
  | "param_retyped" => some ([one [⟨"a", a, none⟩, k]], [one [⟨"a", b, none⟩, k]])
  | "param_renamed" | "declaration_text_only" =>
    some ([one [⟨"a", a, none⟩, k]], [one [⟨"a", a, none⟩, k]])
  | "params_reordered" => some ([one [⟨"a", a, none⟩, k]], [one [k, ⟨"a", a, none⟩]])
  | "default_argument_changed" =>
    some ([one [⟨"a", a, none⟩, { k with default := some 3 }]],
      [one [⟨"a", a, none⟩, { k with default := some 4 }]])
  | "became_inline" => some ([one [⟨"a", a, none⟩, k]],
      [{ one [⟨"a", a, none⟩, k] with home := .client }])
  | "became_out_of_line" => some ([{ one [⟨"a", a, none⟩, k] with home := .client }],
      [one [⟨"a", a, none⟩, k]])
  | "noexcept_added" => some ([one [⟨"a", a, none⟩, k]],
      [{ one [⟨"a", a, none⟩, k] with quiet := true }])
  | "noexcept_removed" => some ([{ one [⟨"a", a, none⟩, k] with quiet := true }],
      [one [⟨"a", a, none⟩, k]])
  | "return_retyped" => some ([{ one [k] with result := some a }],
      [{ one [k] with result := some b }])
  | "return_pointee_cv" => some ([{ one [k] with result := some (.ptr a) }],
      [{ one [k] with result := some (.ptr (.const a)) }])
  | "return_pointer_level" => some ([{ one [k] with result := some (.ptr a) }],
      [{ one [k] with result := some (.ptr (.ptr a)) }])
  | "param_pointee_cv" => some ([one [⟨"a", .ptr a, none⟩, k]],
      [one [⟨"a", .ptr (.const a), none⟩, k]])
  | "param_pointer_level" => some ([one [⟨"a", .ptr a, none⟩, k]],
      [one [⟨"a", .ptr (.ptr a), none⟩, k]])
  | "param_qualifier_change" => some ([one [⟨"a", a, none⟩, k]],
      [one [⟨"a", .const a, none⟩, k]])
  | "param_reference_change" => some ([one [⟨"a", a, none⟩, k]],
      [one [⟨"a", .ref (.const a), none⟩, k]])
  | "visibility_change" | "export_declaration_mismatch" =>
    some ([one [⟨"a", a, none⟩, k]], [{ one [⟨"a", a, none⟩, k] with home := .nowhere }])
  | "language_linkage_change" => some ([one [⟨"a", a, none⟩, k]],
      [{ one [⟨"a", a, none⟩, k] with cLinkage := true }])
  | "variadic_change" => some ([one [⟨"a", a, none⟩, k]],
      [{ one [⟨"a", a, none⟩, k] with ellipsis := true }])
  | "nonpublic_method_added" => some ([one [k]],
      [one [k], { one [⟨"a", a, none⟩, k] with name := "v_more", usable := false }])
  | "nonpublic_method_removed" => some ([one [k],
      { one [⟨"a", a, none⟩, k] with name := "v_more", usable := false }], [one [k]])
  | "access_widened" => some ([one [k],
      { one [⟨"a", a, none⟩, k] with name := "v_more", usable := false }],
      [one [k], { one [⟨"a", a, none⟩, k] with name := "v_more" }])
  | "default_argument_added" => some ([one [⟨"a", a, none⟩, k]],
      [one [⟨"a", a, none⟩, { k with default := some 3 }]])
  | "default_argument_removed" => some
      ([one [⟨"a", a, none⟩, { k with default := some 3 }]], [one [⟨"a", a, none⟩, k]])
  | "explicit_added" => some ([one [⟨"a", a, none⟩, k]],
      [{ one [⟨"a", a, none⟩, k] with converts := false }])
  | "explicit_removed" => some ([{ one [⟨"a", a, none⟩, k] with converts := false }],
      [one [⟨"a", a, none⟩, k]])
  | "inline_added" => some ([one [k]],
      [one [k], { one [⟨"a", a, none⟩, k] with name := "v_more", home := .client }])
  | "inline_removed" => some ([{ one [⟨"a", a, none⟩, k] with home := .client }], [])
  | "inline_signature_changed" => some
      ([{ one [⟨"a", a, none⟩, k] with home := .client }],
       [{ one [⟨"a", b, none⟩, k] with home := .client }])
  | "operator_added" => some ([one [k]], [one [k], shift])
  | "operator_removed" => some ([shift, one [k]], [one [k]])
  | "const_added" => some ([one [⟨"a", a, none⟩, k]],
      [{ one [⟨"a", a, none⟩, k] with constQual := true }])
  | "const_removed" => some ([{ one [⟨"a", a, none⟩, k] with constQual := true }],
      [one [⟨"a", a, none⟩, k]])
  | "static_added" => some ([one [⟨"a", a, none⟩, k]],
      [{ one [⟨"a", a, none⟩, k] with object := false }])
  | "static_removed" => some ([{ one [⟨"a", a, none⟩, k] with object := false }],
      [one [⟨"a", a, none⟩, k]])
  | "ref_qualifier_change" => some ([one [⟨"a", a, none⟩, k]],
      [{ one [⟨"a", a, none⟩, k] with refQual := true }])
  | "access_narrowed" => some ([one [⟨"a", a, none⟩, k]],
      [{ one [⟨"a", a, none⟩, k] with usable := false }])
  | "deleted" => some ([one [⟨"a", a, none⟩, k]],
      [{ one [⟨"a", a, none⟩, k] with usable := false, home := .nowhere }])
  | _ => none
where
  one (ps : List Param) : Fn := { base with params := ps }
  /-- `<<`, with a class on its left when it is no member. -/
  shift : Fn := { base with
    name := "<<"
    params := (if base.object then [] else [⟨"s", .cls "point" (.cons .float (.cons .float .none)) true false, none⟩])
      ++ [⟨"a", a, none⟩] }

/-- The common name of an edit that a construct calls its own. -/
def common : String → String
  | "function_added" | "method_added" => "added"
  | "function_removed" | "method_removed" => "removed"
  | "function_renamed" | "method_renamed" => "renamed"
  | "exception_spec_change" => "noexcept_added"
  | "ctor_overload_added" => "overload_added"
  | "ctor_param_added" => "param_added"
  | "ctor_param_added_defaulted" => "param_added_defaulted"
  | "ctor_param_retyped" => "param_retyped"
  | "ctor_removed" => "overload_removed"
  | "ctor_became_inline" => "became_inline"
  | "ctor_became_out_of_line" => "became_out_of_line"
  | "ctor_text_only" => "param_renamed"
  | "member_operator_added" => "operator_added"
  | "member_operator_removed" => "operator_removed"
  | "friend_function_added" => "added"
  | "friend_function_removed" => "removed"
  | e => e

/-- **The first constructor takes the empty initializer away**: the class is
no aggregate and has no default constructor any more ([class.default.ctor]/1).
Nothing the program holds changes, as it is as trivial to copy as before. -/
def Case.firstCtor (_ : Case) : Outcome :=
  { old := .keeps, rebuilt := .rejects }

def Case.callable (c : Case) (a b : Ty) : Option Outcome := do
  let friend := c.construct = "hidden_friend"
  let member := ["method", "special_member"].contains c.construct || c.edit.startsWith "member_"
  let base : Fn :=
    { scope := c.context, name := "v_call", params := [], object := member
      cLinkage := c.cLinkage }
  let (old, new) ← shared a b base (common c.edit)
  -- A friend takes the object, whose class its name spells. One of a template
  -- is defined in the class, so each program has its own.
  let befriend (f : Fn) : Fn := if friend then
      { f with
        params := ⟨"s", .ref (.cls c.context (.cons .int .none) true false), none⟩ :: f.params
        home := if c.context = "class_template" then .client else f.home }
    else f
  let (old, new) := (old.map befriend, new.map befriend)
  let new := if c.context = "class_template" && !friend then
      -- An explicit instantiation defines the inline members too.
      new.map fun f => if f.home = .client then { f with home := .library } else f
    else new
  let f ← old.head?
  let seen := old.map fun g => if c.context = "class_template" && !friend && g.home = .client
    then { g with home := .library } else g
  let f := if c.edit = "became_out_of_line" || c.edit = "ctor_became_out_of_line"
    then f else (seen.head?).getD f
  return { edited c.cxx f new with others := otherUses a b f new }

end AbiLean.ApiVariants
