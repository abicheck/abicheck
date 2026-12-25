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

/-- A type as a header writes it, each alias replaced by the type it names
([dcl.typedef]). -/
def read (aliases : List (String × Ty)) : Ty → Ty
  | named n => (aliases.lookup n).getD (.named n)
  | ptr t => ptr (t.read aliases)
  | ref t => ref (t.read aliases)
  | rref t => rref (t.read aliases)
  | const t => const (t.read aliases)
  | t => t

def arithmetic : Ty → Bool
  | bool | char | int | long | double => true
  | _ => false

/-- How a result reaches the caller on x86-64: same class, same registers. A
`bool` has a place of its own: its caller reads only 0 and 1 there (System V
ABI 3.2.3), which no `char` promises. -/
inductive Slot where
  | none | flag | gp (bytes : Nat) | sse | pointer | record (name : String)
  deriving DecidableEq, Repr

def slot : Ty → Slot
  | void => .none
  | bool => .flag
  | char => .gp 1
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

/-- The declaration that a header writes with these aliases in scope. -/
def Fn.read (aliases : List (String × Ty)) (f : Fn) : Fn :=
  { f with params := f.params.map (Ty.read aliases), ret := f.ret.read aliases }

def Fn.contract (f : Fn) : Contract := ⟨f.member, f.ret.slot⟩

def exports (fs : List Fn) : Library Sym Contract :=
  (fs.filter fun f => f.placement = .library).map fun f => (f.sym, f.contract)

/-! ## Overload resolution ([over.match]), for the argument forms clients use -/

structure Arg where
  ty : Ty
  lvalue : Bool := false
  deriving DecidableEq, Repr

/-- The integral promotions of the types here ([conv.prom]). -/
def Ty.promotes : Ty → Ty → Bool
  | bool, int | char, int => true
  | _, _ => false

/-- How a value of one type becomes another ([over.ics.scs]): 4 unchanged,
3 a pointee's qualification added, 2 promotion, 1 conversion, 0 not at all. -/
def convert (source target : Ty) : Nat :=
  if source = target then 4
  else match source, target with
    | .ptr s, .ptr (.const t) => if s = t then 3 else 0
    | .ptr _, .bool => 1
    | s, t => if s.promotes t then 2 else if s.arithmetic && t.arithmetic then 1 else 0

/-- What a parameter of reference type binds. -/
structure Binding where
  rvalueRef : Bool
  to : Ty
  isConst : Bool
  /-- The object parameter of a member function without a ref-qualifier: it
  binds a temporary too, so the rvalue rule does not compare it. -/
  anyValue : Bool := false
  deriving DecidableEq, Repr

/-- An implicit conversion sequence: its rank and, for a reference, the
binding that ranks two sequences of one rank. -/
structure Conversion where
  rank : Nat
  binding : Option Binding := none
  deriving DecidableEq, Repr

/-- The rank of converting `a` to a parameter of the type. A reference binds a
temporary where the argument has another type, except a plain `T &`
([dcl.init.ref]). -/
def rank (a : Arg) : Ty → Nat
  | .ref (.const t) => convert a.ty.param t.param
  | .ref t => if a.lvalue && a.ty = t then 4 else 0
  | .rref t =>
    if a.ty.param = t.param then
      if !a.lvalue && (a.ty = t || a.ty.param ≠ t) then 4 else 0
    else convert a.ty.param t.param
  | t => convert a.ty.param t.param

def binding : Ty → Option Binding
  | .ref (.const t) => some { rvalueRef := false, to := t, isConst := true }
  | .ref t => some { rvalueRef := false, to := t, isConst := false }
  | .rref (.const t) => some { rvalueRef := true, to := t, isConst := true }
  | .rref t => some { rvalueRef := true, to := t, isConst := false }
  | _ => none

/-- The better of two sequences ([over.ics.rank]): the rank decides, then an
rvalue reference wins over an lvalue reference, then the reference to the less
qualified type. A reference and a value of one rank tie: `f(int)` beside
`f(const int &)` leaves `f(1)` ambiguous. -/
def Conversion.beats (a b : Conversion) : Bool :=
  b.rank < a.rank || (a.rank = b.rank && match a.binding, b.binding with
    | some x, some y =>
      (x.rvalueRef && !y.rvalueRef && !y.anyValue) ||
        (x.to = y.to && !x.isConst && y.isConst)
    | _, _ => false)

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

/-- The implicit object parameter is a reference to the class ([over.match.funcs]);
a static member has none that ranks. `none`: the object cannot bind to it. -/
def objectConversion (o : Option Object) (f : Fn) : Option Conversion :=
  match o with
  | .none => if f.member then none else some { rank := 4 }
  | some o =>
    if !f.member then some { rank := 4 }
    else if o.isConst && !f.constQual then none
    else
      let to : Ty := .named (f.scope.getLast?.getD "")
      match f.refQual, o.lvalue with
      | .rvalue, true => none
      | .rvalue, false => some ⟨4, some { rvalueRef := true, to, isConst := f.constQual }⟩
      | .lvalue, false =>
        if f.constQual then some ⟨4, some { rvalueRef := false, to, isConst := true }⟩ else none
      | q, _ => some ⟨4, some
        { rvalueRef := false, to, isConst := f.constQual, anyValue := q = .none }⟩

/-- The conversions of a viable candidate, the object's first. -/
def viable (o : Option Object) (args : List Arg) (f : Fn) : Option (List Conversion) :=
  if args.length ≤ f.params.length ∧ f.params.length ≤ args.length + f.defaults.length then
    (objectConversion o f).bind fun object =>
      let given := (args.zip f.params).map fun (a, p) => { rank := rank a p, binding := binding p }
      if given.all (0 < ·.rank) then some (object :: given) else none
  else none

/-- [over.match.best]: no argument converts worse and one converts better. -/
def betterRanks (a b : List Conversion) : Bool :=
  (a.zip b).all (fun (x, y) => !y.beats x) && (a.zip b).any fun (x, y) => x.beats y

/-- Whether no argument tells the two apart. -/
def sameRanks (a b : List Conversion) : Bool :=
  (a.zip b).all fun (x, y) => !x.beats y && !y.beats x

def better (a b : List Conversion × Fn) : Bool :=
  betterRanks a.1 b.1 || (sameRanks a.1 b.1 && !a.2.isTemplate && b.2.isTemplate)

theorem beats_irrefl (x : Conversion) : x.beats x = false := by
  cases h : x.binding with
  | none => simp [Conversion.beats, h]
  | some y => cases hr : y.rvalueRef <;> cases hc : y.isConst <;> simp [Conversion.beats, h, hr, hc]

theorem betterRanks_irrefl (ranks : List Conversion) : betterRanks ranks ranks = false := by
  simp only [betterRanks, Bool.and_eq_false_iff]
  right
  induction ranks with
  | nil => rfl
  | cons x xs ih => simp [beats_irrefl, ih]

/-- The one best viable function, or `none` when none or several are best. -/
def choose (fs : List Fn) (scope : List String) (name : String) (args : List Arg)
    (o : Option Object) : Option Fn :=
  let candidates := fs.filterMap fun f =>
    if f.scope = scope && f.name = name then (viable o args f).map fun r => (r, f) else none
  match candidates.filter fun c => candidates.all fun d => c = d || better c d with
  | [c] => some c.2
  | _ => none

def usable (f : Fn) : Bool := f.placement ≠ .deleted && f.access = .pub

/-- Whether a client can use a result of type `r` where it writes `to`. `T &&`
binds the returned object itself, which keeps its `const` only when it is of
class type ([expr.type]). -/
def convertible (r to : Ty) : Bool :=
  match to with
  | .void => true
  | .rref t =>
    match r with
    | .const u => u = t && match u with | .named _ => false | _ => true
    | .ref _ => false
    | .rref u => u = t
    | u => u = t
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
