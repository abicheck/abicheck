import AbiLean.ApiBasis.Core

/-!
# Functions of a C++ header: linkage name, calling contract, overload choice

The Itanium C++ ABI name of a function (5.1) holds its scope, name, parameter
types without top-level cv, and the cv- and ref-qualifier of a member. It does
not hold `static`, access, `noexcept`, default arguments, or the return type
of a non-template. What it omits and the call still depends on is the
`Contract`: whether an object pointer is passed and how the result returns.
-/
namespace AbiLean.ApiBasis

inductive Ty where
  | void | bool | char | int | long | double
  | named (name : String)
  | ptr (to : Ty)
  | ref (to : Ty)
  | rref (to : Ty)
  | const (of : Ty)
  deriving DecidableEq, Repr

namespace Ty

/-- A parameter's top-level cv is not part of the function type ([dcl.fct]). -/
def param : Ty → Ty
  | const t => t
  | t => t

def arithmetic : Ty → Bool
  | bool | char | int | long | double => true
  | _ => false

/-- How a result reaches the caller on x86-64: same class, same registers. -/
inductive Slot where
  | none | gp (bytes : Nat) | sse | pointer | record (name : String)
  deriving DecidableEq, Repr

def slot : Ty → Slot
  | void => .none
  | bool | char => .gp 1
  | int => .gp 4
  | long => .gp 8
  | double => .sse
  | named n => .record n
  | ptr _ | ref _ | rref _ => .pointer
  | const t => t.slot

end Ty

inductive Access where
  | pub | prot | priv
  deriving DecidableEq, Repr

inductive RefQual where
  | none | lvalue | rvalue
  deriving DecidableEq, Repr

/-- Where the definition of a used function comes from. -/
inductive Placement where
  /-- Out of line: the client imports the library's symbol. -/
  | library
  /-- Inline, `constexpr` or a template: the client carries its own copy. -/
  | client
  /-- `= delete`: named by overload resolution, defined nowhere. -/
  | deleted
  deriving DecidableEq, Repr

structure Fn where
  scope : List String := []
  name : String
  params : List Ty := []
  ret : Ty := .int
  /-- A non-static member function: an object pointer is passed. -/
  member : Bool := false
  constQual : Bool := false
  refQual : RefQual := .none
  access : Access := .pub
  isNoexcept : Bool := false
  isConstexpr : Bool := false
  isExplicit : Bool := false
  isTemplate : Bool := false
  /-- Values of the trailing defaulted parameters. -/
  defaults : List Int := []
  paramNames : List String := []
  placement : Placement := .library
  /-- What a call contributes to the client's output, defaults aside. -/
  value : Int := 0
  deriving DecidableEq, Repr

/-- The parts of a declaration the Itanium name encodes. -/
structure Sym where
  scope : List String
  name : String
  params : List Ty
  constQual : Bool
  refQual : RefQual
  /-- 5.1.5.3: only a template instantiation's name holds the return type. -/
  templateRet : Option Ty
  deriving DecidableEq, Repr

structure Contract where
  thisPassed : Bool
  result : Ty.Slot
  deriving DecidableEq, Repr

def Fn.sym (f : Fn) : Sym :=
  ⟨f.scope, f.name, f.params.map Ty.param, f.constQual, f.refQual,
    if f.isTemplate then some f.ret else none⟩

def Fn.contract (f : Fn) : Contract := ⟨f.member, f.ret.slot⟩

def exports (fs : List Fn) : Library Sym Contract :=
  (fs.filter fun f => f.placement = .library).map fun f => (f.sym, f.contract)

/-! ## Overload resolution ([over.match]), for the argument forms clients use -/

structure Arg where
  ty : Ty
  lvalue : Bool := false
  deriving DecidableEq, Repr

/-- Rank of the implicit conversion: 3 exact, 2 qualification or reference to
const, 1 arithmetic conversion, 0 none. -/
def rank (a : Arg) : Ty → Nat
  | .ref (.const t) => if a.ty.param = t then 2 else if a.ty.arithmetic && t.arithmetic then 1 else 0
  | .ref t => if a.lvalue && a.ty = t then 3 else 0
  | .rref t => if !a.lvalue && a.ty = t then 3 else 0
  | .ptr (.const t) =>
    if a.ty = .ptr (.const t) then 3 else if a.ty = .ptr t then 2 else 0
  | t =>
    if a.ty.param = t.param then 3
    else if a.ty.arithmetic && t.param.arithmetic then 1 else 0

/-- The object a member call is made on. -/
structure Object where
  isConst : Bool := false
  lvalue : Bool := true
  deriving DecidableEq, Repr

inductive Use where
  /-- `f(args)`, on an object when `object` is given. -/
  | call (scope : List String) (name : String) (args : List Arg)
      (object : Option Object := none) (constant : Bool := false)
      (resultTo : Ty := .int)
  /-- `noexcept(f(args))` read by the client. -/
  | noexceptOf (scope : List String) (name : String) (args : List Arg)
      (object : Option Object := none)
  deriving DecidableEq, Repr

def objectRank (o : Option Object) (f : Fn) : Nat :=
  match o with
  | none => if f.member then 0 else 3
  | some o =>
    if !f.member then 3
    else if o.isConst && !f.constQual then 0
    else match f.refQual, o.lvalue with
      | .rvalue, true => 0
      | .lvalue, false => if f.constQual then 2 else 0
      | _, _ => if f.constQual && !o.isConst then 2 else 3

/-- The conversion ranks of a viable candidate. -/
def viable (o : Option Object) (args : List Arg) (f : Fn) : Option (List Nat) :=
  if args.length ≤ f.params.length ∧ f.params.length ≤ args.length + f.defaults.length then
    let ranks := objectRank o f :: (args.zip f.params).map fun (a, p) => rank a p
    if ranks.all (0 < ·) then some ranks else none
  else none

def noWorse (a b : List Nat) : Bool := (a.zip b).all fun (x, y) => y ≤ x

def better (a b : List Nat × Fn) : Bool :=
  noWorse a.1 b.1 && (a.1 ≠ b.1 || (!a.2.isTemplate && b.2.isTemplate))

/-- The one best viable function, or `none` when none or several are best. -/
def choose (fs : List Fn) (scope : List String) (name : String) (args : List Arg)
    (o : Option Object) : Option Fn :=
  let candidates := fs.filterMap fun f =>
    if f.scope = scope && f.name = name then (viable o args f).map fun r => (r, f) else none
  match candidates.filter fun c => candidates.all fun d => c = d || better c d with
  | [c] => some c.2
  | _ => none

def usable (f : Fn) : Bool := f.placement ≠ .deleted && f.access = .pub

def convertible (r to : Ty) : Bool :=
  match to with
  | .void => true
  | _ =>
    let value : Ty := match r with
      | .ref t | .rref t => t.param
      | t => t.param
    value = to || (value.arithmetic && to.arithmetic)

def chosen (fs : List Fn) : Use → Option Fn
  | .call s n a o _ _ => choose fs s n a o
  | .noexceptOf s n a o => choose fs s n a o

/-- Defaults the call takes from the header, summed into its output. -/
def defaulted (f : Fn) (given : Nat) : Int :=
  (f.defaults.drop (f.defaults.length - (f.params.length - given))).foldl (· + ·) 0

/-- The output of one use, or `none` when it is ill-formed. -/
def evaluate (fs : List Fn) (u : Use) : Option Int :=
  match chosen fs u with
  | none => none
  | some f =>
    if !usable f then none
    else match u with
      | .call _ _ args _ constant to =>
        if (constant && !f.isConstexpr) || !convertible f.ret to then none
        else some (f.value + defaulted f args.length)
      | .noexceptOf _ _ _ _ => some (if f.isNoexcept then 1 else 0)

/-- What the built client imports: the symbol of every library definition it
calls. `noexcept` is an unevaluated operand and imports nothing. -/
def imports (fs : List Fn) (uses : List Use) : List (Sym × Contract) :=
  uses.filterMap fun u => match u, chosen fs u with
    | .call .., some f => if f.placement = .library then some (f.sym, f.contract) else none
    | _, _ => none

/-- One edit: the declarations of both releases and the client's uses. -/
structure FnEdit where
  cls : String
  edit : String
  old : List Fn
  new : List Fn
  uses : List Use

def FnEdit.row (e : FnEdit) : Row :=
  { cls := e.cls, edit := e.edit
    old := oldClient (imports e.old e.uses) (exports e.new)
    rebuilt := rebuilt (e.uses.map (evaluate e.old)) (e.uses.map (evaluate e.new)) }

/-- The old source is a valid client of the old release. -/
def FnEdit.wellFormed (e : FnEdit) : Bool :=
  e.uses.all (fun u => (evaluate e.old u).isSome) &&
    decide (oldClient (imports e.old e.uses) (exports e.old) = .keeps)

/-! ## Edits the name does not record, for every declaration -/

theorem access_not_mangled (f : Fn) (a : Access) : { f with access := a }.sym = f.sym := rfl
theorem noexcept_not_mangled (f : Fn) (b : Bool) : { f with isNoexcept := b }.sym = f.sym := rfl
theorem defaults_not_mangled (f : Fn) (d : List Int) : { f with defaults := d }.sym = f.sym := rfl
theorem names_not_mangled (f : Fn) (n : List String) : { f with paramNames := n }.sym = f.sym := rfl
theorem static_not_mangled (f : Fn) (b : Bool) : { f with member := b }.sym = f.sym := rfl
theorem return_not_mangled (f : Fn) (t : Ty) (h : f.isTemplate = false) :
    { f with ret := t }.sym = f.sym := by simp [Fn.sym, h]
theorem return_mangled_in_template (f : Fn) (t : Ty) (h : f.isTemplate = true)
    (ne : t ≠ f.ret) : { f with ret := t }.sym ≠ f.sym := by
  simp [Fn.sym, h, ne]

theorem const_mangled (f : Fn) : { f with constQual := !f.constQual }.sym ≠ f.sym := by
  simp [Fn.sym]
theorem ref_qualifier_mangled (f : Fn) (r : RefQual) (ne : r ≠ f.refQual) :
    { f with refQual := r }.sym ≠ f.sym := by simp [Fn.sym, ne]
theorem parameters_mangled (f : Fn) (ps : List Ty)
    (ne : ps.map Ty.param ≠ f.params.map Ty.param) :
    { f with params := ps }.sym ≠ f.sym := by simp [Fn.sym, ne]
/-- A parameter's own `const` is not in the function type. -/
theorem parameter_const_not_mangled (f : Fn) (t : Ty) (rest : List Ty) (h : t.param = t) :
    { f with params := .const t :: rest }.sym = { f with params := t :: rest }.sym := by
  simp only [Fn.sym, List.map_cons, h]; rfl

/-- `static` keeps the symbol and drops the object pointer: the old call
passes its arguments one register off. -/
theorem static_changes_contract (f : Fn) :
    { f with member := !f.member }.contract ≠ f.contract := by simp [Fn.contract]
theorem return_class_changes_contract (f : Fn) (t : Ty) (ne : t.slot ≠ f.ret.slot) :
    { f with ret := t }.contract ≠ f.contract := by simp [Fn.contract, ne]

private theorem bind_single (f g : Fn) (hg : g.placement = .library)
    (hs : g.sym = f.sym) : bind (exports [g]) f.sym = some g.contract := by
  simp [exports, hg, bind, hs]

/-- For every library function: an edit that keeps its symbol and contract
keeps every client built against it, whatever else the header now says. -/
theorem same_symbol_and_contract_keeps (f g : Fn) (placed : g.placement = .library)
    (sym : g.sym = f.sym) (contract : g.contract = f.contract) :
    oldClient [(f.sym, f.contract)] (exports [g]) = .keeps :=
  (keeps_iff _ _).mpr fun n hn => by
    cases List.mem_singleton.mp hn
    exact contract ▸ bind_single f g placed sym

/-- And one that keeps the symbol but not the contract breaks them. -/
theorem same_symbol_other_contract_breaks (f g : Fn) (placed : g.placement = .library)
    (sym : g.sym = f.sym) (contract : g.contract ≠ f.contract) :
    oldClient [(f.sym, f.contract)] (exports [g]) = .breaks :=
  changed_contract_breaks _ _ (f.sym, f.contract) g.contract
    (List.mem_singleton.mpr rfl) (bind_single f g placed sym) contract

theorem other_symbol_breaks (f g : Fn) (sym : g.sym ≠ f.sym) :
    oldClient [(f.sym, f.contract)] (exports [g]) = .breaks := by
  apply missing_symbol_breaks _ _ (f.sym, f.contract) (List.mem_singleton.mpr rfl)
  by_cases h : g.placement = .library <;> simp [exports, h, bind, sym]

theorem withdrawn_definition_breaks (f g : Fn) (gone : g.placement ≠ .library) :
    oldClient [(f.sym, f.contract)] (exports [g]) = .breaks := by
  apply missing_symbol_breaks _ _ (f.sym, f.contract) (List.mem_singleton.mpr rfl)
  simp [exports, gone, bind]

end AbiLean.ApiBasis
