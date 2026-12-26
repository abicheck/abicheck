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

/-- Typedefs and alias-declarations, their targets free of either. -/
abbrev Typedefs := List (String × Ty)

/-- A typedef-name is another spelling of its target ([dcl.typedef]/2). -/
def Ty.expand (as : Typedefs) : Ty → Ty
  | .named n => (as.lookup n).getD (.named n)
  | .ptr t => .ptr (t.expand as)
  | .ref t => .ref (t.expand as)
  | .rref t => .rref (t.expand as)
  | .const t => .const (t.expand as)
  | t => t

def Fn.expand (as : Typedefs) (f : Fn) : Fn :=
  { f with params := f.params.map (Ty.expand as), ret := f.ret.expand as }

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

/-- For a pointer type: whether each pointee is const, outermost first, and the
type behind the last one. -/
def Ty.levels : Ty → List Bool × Ty
  | .ptr (.const t) => (true :: t.levels.1, t.levels.2)
  | .ptr t => (false :: t.levels.1, t.levels.2)
  | t => ([], t)

/-- [conv.qual]/3: const may be added behind a pointer, at a deeper level only
when every level before it is const in the target; it is never dropped. -/
def qualifies : (const : Bool) → List Bool → List Bool → Bool
  | _, [], [] => true
  | c, a :: as, b :: bs => (a == b || (b && c)) && qualifies (c && b) as bs
  | _, _, _ => false

def Ty.isClass : Ty → Bool
  | .named _ => true
  | _ => false

/-- How a parameter takes its argument. -/
inductive Binding where
  | value | lvalueRef (const : Bool) | rvalueRef (const : Bool)
  /-- The object of a member function without a ref-qualifier, which takes an
  lvalue and an rvalue alike ([over.ics.rank]/3.2.3). -/
  | object (const : Bool)
  deriving DecidableEq, Repr

def Binding.toConst : Binding → Bool
  | value => false
  | lvalueRef c | rvalueRef c | object c => c

/-- An implicit conversion sequence, as far as [over.ics.rank] compares them. -/
structure Ics where
  /-- [over.ics.scs]: 3 exact match, 2 promotion, 1 conversion. A reference to
  the argument's own type and an added const are exact matches. -/
  tier : Nat
  binding : Binding := .value
  /-- The type it ends in, or the one the reference refers to, without const. -/
  to : Ty := .void
  /-- The const levels of the pointer it ends in. -/
  quals : List Bool := []
  pointerToBool : Bool := false
  /-- The object of a static member: worse than nothing, better than nothing. -/
  neutral : Bool := false
  deriving DecidableEq, Repr

/-- [conv.prom]: the types narrower than `int` promote to `int` alone. -/
def Ty.promotesTo (a t : Ty) : Bool := (a = .bool || a = .char) && t = .int

/-- The standard conversion of a value; neither type has a const of its own. -/
def standard (a t : Ty) : Option Ics :=
  let (l, b) := a.levels
  let (m, c) := t.levels
  if b = c && qualifies true l m then some { tier := 3, to := t, quals := m }
  else if a.arithmetic && t.arithmetic then
    some { tier := if a.promotesTo t then 2 else 1, to := t }
  else match l, m with
    | _ :: _, [] => if t = .bool then some { tier := 1, to := t, pointerToBool := true } else none
    -- To `void *`, which may not drop the const of what is pointed to.
    | x :: _, [y] => if c = .void && (y || !x) then some { tier := 1, to := t, quals := m } else none
    | _, _ => none

/-- [conv.qual]/2: the same type but for the const of any level. -/
def Ty.similar (a t : Ty) : Bool :=
  a.levels.1.length = t.levels.1.length && a.levels.2 = t.levels.2

/-- [over.best.ics]: a parameter initialized with the argument. -/
def conversion (a : Arg) : Ty → Option Ics
  | .ref (.const t) =>
    (standard a.ty.param t).map fun s => { s with binding := .lvalueRef true }
  | .ref t =>
    if a.lvalue && a.ty = t then
      some { tier := 3, binding := .lvalueRef false, to := t, quals := t.levels.1 }
    else none
  | .rref t =>
    -- An lvalue binds only through a temporary, of a type the parameter's is not
    -- reference-related to ([dcl.init.ref]/5).
    if a.lvalue && a.ty.param.similar t.param then none
    -- An rvalue of class type keeps its const ([expr.type]/2), which `T &&` drops.
    else if a.ty = .const t && t.isClass then none
    else (standard a.ty.param t.param).map fun s => { s with binding := .rvalueRef (t ≠ t.param) }
  | t => standard a.ty.param t.param

/-- [over.ics.rank]: `x` is the better sequence. An identity and a reference
binding of the same type are alike, so `f(T)` ties with `f(const T &)`. -/
def Ics.beats (x y : Ics) : Bool :=
  if x.neutral || y.neutral then false
  else if x.tier ≠ y.tier then y.tier < x.tier
  else if x.pointerToBool ≠ y.pointerToBool then y.pointerToBool
  else if x.quals ≠ y.quals then
    x.quals.length = y.quals.length && (x.quals.zip y.quals).all fun (a, b) => !a || b
  else match x.binding, y.binding with
    | .rvalueRef _, .lvalueRef _ => true
    | .value, _ | _, .value | .lvalueRef _, .rvalueRef _ => false
    | b, c => x.to = y.to && !b.toConst && c.toConst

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

/-- The implicit object parameter: `X &`, `const X &` or, for `&&`, `X &&`. -/
def objectConversion (o : Option Object) (f : Fn) : Option Ics :=
  match o with
  | none => if f.member then none else some { tier := 3, neutral := true }
  | some o =>
    if !f.member then some { tier := 3, neutral := true }
    else if o.isConst && !f.constQual then none
    else match f.refQual, o.lvalue with
      | .rvalue, true => none
      | .rvalue, false => some { tier := 3, binding := .rvalueRef f.constQual }
      | .lvalue, false =>
        if f.constQual then some { tier := 3, binding := .lvalueRef true } else none
      | .lvalue, true => some { tier := 3, binding := .lvalueRef f.constQual }
      | .none, _ => some { tier := 3, binding := .object f.constQual }

/-- The conversion sequences of a viable candidate, the object's first. -/
def viable (o : Option Object) (args : List Arg) (f : Fn) : Option (List Ics) :=
  if args.length ≤ f.params.length ∧ f.params.length ≤ args.length + f.defaults.length then
    match objectConversion o f, (args.zip f.params).mapM fun (a, p) => conversion a p with
    | some x, some xs => some (x :: xs)
    | _, _ => none
  else none

def noWorse (a b : List Ics) : Bool := (a.zip b).all fun (x, y) => !y.beats x

/-- [over.match.best]/2: no argument converts worse, and one converts better. -/
def wins (a b : List Ics) : Bool :=
  noWorse a b && (a.zip b).any fun (x, y) => x.beats y

theorem beats_irrefl (x : Ics) : x.beats x = false := by
  cases h : x.binding <;> simp [Ics.beats, h]

theorem wins_irrefl (xs : List Ics) : wins xs xs = false := by
  simp only [wins, Bool.and_eq_false_iff]
  right
  induction xs with
  | nil => rfl
  | cons x xs ih => simp [beats_irrefl, ih]

def better (a b : List Ics × Fn) : Bool :=
  wins a.1 b.1 ||
    (noWorse a.1 b.1 && noWorse b.1 a.1 && !a.2.isTemplate && b.2.isTemplate)

/-- The one candidate `beats` says is better than every other. -/
def unique {α : Type} [DecidableEq α] (beats : α → α → Bool) (cs : List α) : Option α :=
  match cs.filter fun c => cs.all fun d => c = d || beats c d with
  | [c] => some c
  | _ => none

/-- The one best viable function, or `none` when none or several are best. -/
def choose (fs : List Fn) (scope : List String) (name : String) (args : List Arg)
    (o : Option Object) : Option Fn :=
  (unique better (fs.filterMap fun f =>
    if f.scope = scope && f.name = name then (viable o args f).map fun r => (r, f)
    else none)).map (·.2)

def usable (f : Fn) : Bool := f.placement ≠ .deleted && f.access = .pub

/-- Whether a result of type `r` initializes a `to`: the conversion of an
argument, with a reference result for an lvalue. -/
def convertible (r to : Ty) : Bool :=
  match to, r with
  | .void, _ => true
  | _, .ref t => (conversion { ty := t, lvalue := true } to).isSome
  | _, .rref t | _, t => (conversion { ty := t } to).isSome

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
  /-- The typedefs the new header spells its types with. -/
  typedefs : Typedefs := []

/-- The new declarations as every compiler reads them. -/
def FnEdit.after (e : FnEdit) : List Fn := e.new.map (·.expand e.typedefs)

def FnEdit.row (e : FnEdit) : Row :=
  { cls := e.cls, edit := e.edit
    old := oldClient (imports e.old e.uses) (exports e.after)
    rebuilt := rebuilt (e.uses.map (evaluate e.old)) (e.uses.map (evaluate e.after)) }

/-- The old source is a valid client of the old release, and uses it: a client
without uses keeps and is accepted whatever the edit. -/
def FnEdit.wellFormed (e : FnEdit) : Bool :=
  !e.uses.isEmpty && e.uses.all (fun u => (evaluate e.old u).isSome) &&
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
