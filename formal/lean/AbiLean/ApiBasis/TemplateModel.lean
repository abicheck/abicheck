import AbiLean.ApiBasis.Function

/-!
# Templates: which definition a use selects, and who provides it

A client instantiates what it uses, so its copy is fixed when it is built. It
imports from the library only an exported function, a declared specialization
of a function template, and a member of a class it was told not to instantiate
(`extern template`). The symbol of each names the template's arguments
(Itanium C++ ABI 5.1.5); an alias is replaced by its target before that.
-/
namespace AbiLean.ApiBasis.Templates

/-- A template argument or a pattern of one: `var i` is parameter `i`. -/
inductive Term where
  | char | short | int | long | llong | double
  | named (n : String) | value (n : Int) | var (i : Nat)
  | ptr (t : Term) | arr (t : Term) | const (t : Term) | ref (t : Term)
  deriving DecidableEq, Repr

namespace Term

/-- Size and alignment in the LP64 data model; a named type is one `int`. -/
def size : Term → Nat
  | .char => 1
  | .short => 2
  | .int | .named _ => 4
  | .const t => t.size
  | _ => 8

def isValue : Term → Bool
  | .value _ => true
  | _ => false

/-- The named types a term mentions. -/
def names : Term → List String
  | .named n => [n]
  | .ptr t | .arr t | .const t | .ref t => t.names
  | _ => []

/-- What two templates are ordered by ([temp.deduct.partial]/5, /7): neither a
reference nor the const under it or of the parameter itself counts. -/
def adjusted : Term → Term
  | .ref (.const t) | .ref t | .const t => t
  | t => t

/-- Some template parameter is in the term. -/
def dependent : Term → Bool
  | .var _ => true
  | .ptr t | .arr t | .const t | .ref t => t.dependent
  | _ => false

/-- The term over parameters numbered from `by'` on. -/
def renamed (by' : Nat) : Term → Term
  | .var i => .var (i + by')
  | .ptr t => .ptr (t.renamed by')
  | .arr t => .arr (t.renamed by')
  | .const t => .const (t.renamed by')
  | .ref t => .ref (t.renamed by')
  | t => t

end Term

abbrev Subst := List (Nat × Term)

def Subst.get (s : Subst) (i : Nat) : Option Term :=
  (s.find? fun e => e.1 = i).map (·.2)

def apply (s : Subst) : Term → Term
  | .var i => (s.get i).getD (.var i)
  | .ptr t => .ptr (apply s t)
  | .arr t => .arr (apply s t)
  | .const t => .const (apply s t)
  | .ref t => .ref (apply s t)
  | t => t

/-- Extend `s` so that the pattern becomes the argument. -/
def unify : Term → Term → Subst → Option Subst
  | .var i, a, s =>
    match s.get i with
    | none => some ((i, a) :: s)
    | some b => if a = b then some s else none
  | .ptr p, .ptr a, s => unify p a s
  | .arr p, .arr a, s => unify p a s
  | .const p, .const a, s => unify p a s
  | .ref p, .ref a, s => unify p a s
  | p, a, s => if p = a then some s else none

def unifyAll : List Term → List Term → Subst → Option Subst
  | [], [], s => some s
  | p :: ps, a :: as, s => (unify p a s).bind (unifyAll ps as)
  | _, _, _ => none

def fits (pattern arguments : List Term) : Bool :=
  (unifyAll pattern arguments []).isSome

/-- [temp.func.order]: `p` is at least as specialized as `q` when `q` accepts
the arguments of `p`, whose parameters stand for unknown types. -/
def atLeast (p q : List Term) : Bool := fits q p

def moreSpecialized (p q : List Term) : Bool := atLeast p q && !atLeast q p

/-- The candidate more specialized than every other one, or `none` when two
fit equally well: the use is ambiguous. -/
def mostSpecialized {α : Type} [DecidableEq α] (args : α → List Term) (cs : List α) :
    Option α := unique (fun c d => moreSpecialized (args c) (args d)) cs

/-! ## Parameter lists -/

structure Param where
  /-- a constant rather than a type -/
  constant : Bool := false
  pack : Bool := false
  default : Option Term := none
  deriving DecidableEq, Repr

/-- One parameter's arguments, as a symbol names them: a pack is bracketed. -/
inductive Slot where
  | one (t : Term)
  | pack (ts : List Term)
  deriving DecidableEq, Repr

def Slot.terms : Slot → List Term
  | .one t => [t]
  | .pack ts => ts

/-- The full argument list a use names, or `none` when it does not fit. -/
def complete : List Param → List Term → Option (List Slot)
  | [], [] => some []
  | [], _ :: _ => none
  | p :: ps, args =>
    if p.pack then
      if ps.isEmpty && args.all (·.isValue == p.constant) then some [.pack args] else none
    else match args with
      | a :: rest =>
        if a.isValue == p.constant then (complete ps rest).map (.one a :: ·) else none
      | [] => p.default.bind fun d => (complete ps []).map (.one d :: ·)

def flat (slots : List Slot) : List Term := slots.flatMap Slot.terms

/-- The primary template's own binding: parameter `i` is argument `i`. -/
def positional (ts : List Term) : Subst := (List.range ts.length).zip ts

/-! ## Definitions -/

/-- An integer expression in a definition: `run i` is the `i`-th run-time
operand (a function argument, or a data member the function reads). -/
inductive Expr where
  | lit (n : Int) | arg (i : Nat) | sizeOf (t : Term) | run (i : Nat) | total
  | add (a b : Expr) | mul (a b : Expr)
  deriving DecidableEq, Repr

def Expr.eval (s : Subst) (operands : List Int) : Expr → Int
  | .lit n => n
  | .arg i => match s.get i with
    | some (.value n) => n
    | _ => 0
  | .sizeOf t => (apply s t).size
  | .run i => operands.getD i 0
  | .total => operands.foldl (· + ·) 0
  | .add a b => a.eval s operands + b.eval s operands
  | .mul a b => a.eval s operands * b.eval s operands

structure Field where
  name : String
  ty : Term
  count : Expr := .lit 1
  deriving DecidableEq, Repr

/-- One definition of a class: the primary template's, or the one a partial or
explicit specialization gives for arguments of the form `form`. -/
structure Pattern where
  form : List Term := []
  fields : List Field := []
  constants : List (String × Expr) := []
  functions : List (String × Expr) := []
  deriving DecidableEq, Repr

structure ClassT where
  name : String
  params : List Param
  primary : Pattern
  specs : List Pattern := []

/-- [temp.spec.partial.match]: the definition a full argument list selects. -/
def select (c : ClassT) (args : List Term) : Option (Pattern × Subst) :=
  match c.specs.filter (fun s => fits s.form args) with
  | [] => some (c.primary, positional args)
  | s :: more => (mostSpecialized Pattern.form (s :: more)).bind fun best =>
      (unifyAll best.form args []).map (best, ·)

structure Placed where
  name : String
  offset : Nat
  ty : Term
  count : Int
  deriving DecidableEq, Repr

abbrev Layout := List Placed

def roundUp (n a : Nat) : Nat := (n + a - 1) / a * a

def place (s : Subst) : Nat → List Field → Layout
  | _, [] => []
  | at_, f :: fs =>
    let ty := apply s f.ty
    let start := roundUp at_ ty.size
    let count := f.count.eval s []
    ⟨f.name, start, ty, count⟩ :: place s (start + ty.size * count.toNat) fs

def Layout.size (l : Layout) : Nat :=
  let align := l.foldl (fun a p => Nat.max a p.ty.size) 1
  match l.getLast? with
  | none => 1
  | some p => roundUp (p.offset + p.ty.size * p.count.toNat) align

/-- An atomic constraint on one type. -/
inductive Atom where
  | minSize (n : Nat) | maxSize (n : Nat)
  deriving DecidableEq, Repr

def Atom.holds (t : Term) : Atom → Bool
  | .minSize n => n ≤ t.size
  | .maxSize n => t.size ≤ n

def satisfied (atoms : List Atom) (t : Term) : Bool := atoms.all (Atom.holds t)

/-- A function template; `declared` are the explicit specializations the
header declares and the library defines. -/
structure FnT where
  name : String
  params : List Param := [{}]
  takes : List Term := [.var 0]
  defaults : List Expr := []
  pack : Bool := false
  atoms : List Atom := []
  concepts : List String := []
  body : Expr
  declared : List (List Term × Expr) := []
  deriving DecidableEq, Repr

/-- An exported function's parameter as the header writes it. -/
inductive Written where
  | plain (t : Term)
  | spec (cls : String) (args : List Term)
  | alias (name : String) (args : List Term)

structure Proto where
  name : String
  takes : List Written
  body : Expr := .run 0

structure Alias where
  name : String
  params : List Param := [{}]
  target : Term

/-- `cls(takes) -> cls<args>`. -/
structure Guide where
  cls : String
  takes : List Term
  args : List Term

structure Header where
  tags : List String := []
  classes : List ClassT := []
  functions : List FnT := []
  aliases : List Alias := []
  variables : List (String × Expr) := []
  concepts : List (String × List Atom) := []
  guides : List Guide := []
  protos : List Proto := []
  /-- `extern template class c<args>;` -/
  externs : List (String × List Term) := []

/-- A header and the class instantiations its library defines. -/
structure Release where
  header : Header
  instances : List (String × List Term) := []

/-! ## Symbols -/

/-- A parameter type in a symbol. -/
inductive Mangled where
  | plain (t : Term)
  | spec (cls : String) (slots : List Slot)
  deriving DecidableEq, Repr

structure Symbol where
  entity : String
  args : List Slot := []
  takes : List Mangled := []
  deriving DecidableEq, Repr

/-- What caller and library must agree on and a symbol does not name: the
layouts of the classes it passes. -/
abbrev Contract := List Layout

variable (h : Header)

/-- A written argument may only name a type the header declares. -/
def declares (args : List Term) : Bool :=
  args.all fun t => t.names.all h.tags.contains

def lookupClass (name : String) : Option ClassT :=
  h.classes.find? fun c => c.name = name

structure Selected where
  slots : List Slot
  definition : Pattern
  subst : Subst

def specialize (name : String) (args : List Term) : Option Selected := do
  let c ← lookupClass h name
  guard (declares h args)
  let slots ← complete c.params args
  let (d, s) ← select c (flat slots)
  pure ⟨slots, d, s⟩

def Selected.layout (s : Selected) : Layout := place s.subst 0 s.definition.fields

def expand (name : String) (args : List Term) : Option Term := do
  let a ← h.aliases.find? fun a => a.name = name
  let slots ← complete a.params args
  pure (apply (positional (flat slots)) a.target)

/-- The type a parameter names, and the layout that goes with it. -/
def resolve : Written → Option (Mangled × Contract)
  | .plain t => some (.plain t, [])
  | .spec c args => (specialize h c args).map fun s => (.spec c s.slots, [s.layout])
  | .alias a args => (expand h a args).map fun t => (.plain t, [])

def resolveAll : List Written → Option (List Mangled × Contract)
  | [] => some ([], [])
  | w :: ws => do
    let (m, c) ← resolve h w
    let (ms, cs) ← resolveAll ws
    pure (m :: ms, c ++ cs)

def protoSymbol (name : String) (takes : List Written) : Option (Symbol × Contract) :=
  (resolveAll h takes).map fun (ms, c) => ({ entity := name, takes := ms }, c)

def memberSymbol (cls fn : String) (s : Selected) : Symbol × Contract :=
  ({ entity := cls ++ "::" ++ fn, args := s.slots }, [s.layout])

def instantiated (name : String) (args : List Term) : Symbol × Contract :=
  ({ entity := name, args := args.map .one }, [])

def exportsOfInstance (i : String × List Term) : List (Symbol × Contract) :=
  match specialize h i.1 i.2 with
  | none => []
  | some s => s.definition.functions.map fun f => memberSymbol i.1 f.1 s

def exports (r : Release) : Library Symbol Contract :=
  r.header.protos.filterMap (fun p => protoSymbol r.header p.name p.takes) ++
  r.header.functions.flatMap (fun f => f.declared.map fun d => instantiated f.name d.1) ++
  r.instances.flatMap (exportsOfInstance r.header)

/-! ## Calls of function templates

Every argument is a prvalue, as the clients pass them. -/

/-- A parameter as `n` arguments see it: its type, and whether it is an
element of a pack. -/
abbrev Taken := Term × Bool

/-- The parameters `n` arguments are matched against. Each element of a pack
deduces by itself, so its template parameters get names of their own. -/
def FnT.patterns (f : FnT) (n : Nat) : List Taken :=
  if f.pack then
    let fixed := f.takes.dropLast
    fixed.map (·, false) ++ (List.range (n - fixed.length)).map fun k =>
      ((f.takes.getLastD .int).renamed (k * f.params.length), true)
  else (f.takes.take n).map (·, false)

def FnT.arity (f : FnT) (n : Nat) : Bool :=
  if f.pack then f.takes.length ≤ n + 1
  else n ≤ f.takes.length && f.takes.length ≤ n + f.defaults.length

/-- [temp.deduct.call]/4: match a pointer with one that a qualification
conversion makes of it. Const may be added behind a pointer where every level
before it is const (*outer*). -/
def deduceQualified (outer : Bool) : Term → Term → Subst → Option Subst
  | .ptr p, .ptr a, s =>
    match unify p a s with
    | some r => some r
    | none => match p, a with
      | .const p, .const a => deduceQualified outer p a s
      | .const p, a => if outer then (unify p a s).or (deduceQualified outer p a s) else none
      | p, a => deduceQualified false p a s
  | _, _, _ => none

/-- Whether each pointee is const, outermost first. -/
def Term.consts : Term → List Bool
  | .ptr (.const t) => true :: t.consts
  | .ptr t => false :: t.consts
  | _ => []

/-- [temp.deduct.call]: match one parameter with an argument, and give the
consts of the pointer it becomes. A non-const reference does not bind a
prvalue. -/
def deduceOne (p a : Term) (s : Subst) : Option (Subst × List Bool) :=
  match p with
  | .ref (.const t) => value t a s
  | .ref _ => none
  | .const t | t => value t a s
where
  value (t a : Term) (s : Subst) : Option (Subst × List Bool) :=
    ((unify t a s).or (deduceQualified true t a s)).map fun r => (r, (apply r t).consts)

def deduceAll : List Term → List Term → Subst → Option (Subst × List (List Bool))
  | [], [], s => some (s, [])
  | p :: ps, a :: as, s => do
    let (s, q) ← deduceOne p a s
    let (s, qs) ← deduceAll ps as s
    pure (s, q :: qs)
  | _, _, _ => none

/-- [temp.deduct.type]/4: a parameter no argument deduces takes its default,
and one without a default fails. Parameters are in declaration order. -/
def defaulted : List Param → Nat → Subst → Option Subst
  | [], _, _ => some []
  | p :: ps, i, s =>
    ((s.get i).or (p.default.map (apply s))).bind fun t =>
      (defaulted ps (i + 1) (if (s.get i).isSome then s else (i, t) :: s)).map ((i, t) :: ·)

def FnT.deduce (f : FnT) (args : List Term) : Option (Subst × List (List Bool)) := do
  let (s, q) ← deduceAll ((f.patterns args.length).map (·.1)) args []
  if f.pack then pure (s, q) else pure (← defaulted f.params 0 s, q)

def FnT.constraints (h : Header) (f : FnT) : List Atom :=
  f.atoms ++ f.concepts.flatMap fun c =>
    ((h.concepts.find? fun e => e.1 = c).map (·.2)).getD [.maxSize 0]

/-- The types the constraints are on: the first parameter's, or every element
of a pack. -/
def FnT.constrained (f : FnT) (s : Subst) : List Term :=
  if f.pack then s.map (·.2) else [(s.get 0).getD .int]

def viable (args : List Term) (f : FnT) : Bool :=
  f.arity args.length &&
  match f.deduce args with
  | none => false
  | some (s, _) => (f.constrained s).all (satisfied (f.constraints h))

def candidates (name : String) (args : List Term) : List FnT :=
  (h.functions.filter fun f => f.name = name).filter (viable h args)

/-- [over.ics.rank]: no argument has a const in `f` that it has not in `g`. -/
def FnT.converts (f g : FnT) (args : List Term) : Bool :=
  match f.deduce args, g.deduce args with
  | some (_, a), some (_, b) => (a.zip b).all fun (x, y) => (x.zip y).all fun (x, y) => !x || y
  | _, _ => false

/-- [temp.func.order]: `g` accepts the parameters of `f`. A parameter that is
no pack takes no element of one ([temp.deduct.type]/10). -/
def FnT.atLeast (f g : FnT) (n : Nat) : Bool :=
  let (a, p) := (f.patterns n, g.patterns n)
  fits (p.map (·.1.adjusted)) (a.map (·.1.adjusted)) &&
    (a.zip p).all fun (x, y) => !x.2 || y.2

/-- [temp.func.order]/6: of two templates that take the same parameters, one
requires every concept the other does, and more. A constraint written out
subsumes and is subsumed by none ([temp.constr.atomic]/2). -/
def FnT.moreConstrained (f g : FnT) : Bool :=
  f.takes = g.takes && g.atoms.isEmpty && g.concepts.all f.concepts.contains &&
    !(f.atoms.isEmpty && f.concepts.all g.concepts.contains)

/-- [over.match.best]/2, for two templates. -/
def FnT.beats (args : List Term) (f g : FnT) : Bool :=
  let (fg, gf) := (f.converts g args, g.converts f args)
  let (x, y) := (f.atLeast g args.length, g.atLeast f args.length)
  fg && (!gf || (x && !y) || (x == y && f.moreConstrained g))

def pick (name : String) (args : List Term) : Option FnT :=
  unique (FnT.beats args) (candidates h name args)

/-- The explicit specialization the header declares for what was deduced. One
of a variadic template is not modelled. -/
def FnT.specialization (f : FnT) (types : List Term) : Option (List Term × Expr) := do
  let (s, _) ← f.deduce types
  if f.pack then none else f.declared.find? fun d => d.1 = s.map (·.2)

def FnT.operands (f : FnT) (given : List Int) : List Int :=
  given ++ (f.defaults.drop (f.defaults.length + given.length - f.takes.length)).map
    (Expr.eval [] [])

/-! ## Uses -/

inductive Use where
  | call (f : String) (args : List (Term × Int))
  | library (f : String) (args : List Written) (operands : List Int)
  | member (cls : String) (args : List Term) (fn : String) (operands : List Int)
  | constant (cls : String) (args : List Term) (name : String)
  | sizeOf (cls : String) (args : List Term)
  | variable (name : String) (args : List Term)
  | deduceField (cls : String) (arg : Term)
  | concept (name : String) (t : Term)
  /-- write through a pointer spelled `name<args>` -/
  | store (name : String) (args : List Term)

/-- The symbol a compiled use imports. -/
def import? : Use → Option (Symbol × Contract)
  | .library f args _ => do
    let need ← protoSymbol h f args
    guard ((h.protos.filterMap fun p => protoSymbol h p.name p.takes).contains need)
    pure need
  | .call f args => do
    let types := args.map (·.1)
    let special ← (← pick h f types).specialization types
    pure (instantiated f special.1)
  | .member cls args fn _ => do
    let s ← specialize h cls args
    guard (h.externs.any fun e =>
      e.1 == cls && ((specialize h cls e.2).map (·.slots)) == some s.slots)
    pure (memberSymbol cls fn s)
  | _ => none

/-- What a use computes, or `none` when it is ill-formed. -/
def compute : Use → Option Int
  | .library f args operands => do
    let need ← protoSymbol h f args
    let p ← h.protos.find? fun p => protoSymbol h p.name p.takes = some need
    pure (p.body.eval [] operands)
  | .call f args => do
    let types := args.map (·.1)
    let best ← pick h f types
    let (s, _) ← best.deduce types
    let body := (best.specialization types).map (·.2)
    pure ((body.getD best.body).eval s (best.operands (args.map (·.2))))
  | .member cls args fn operands => do
    let s ← specialize h cls args
    let f ← s.definition.functions.find? fun f => f.1 = fn
    pure (f.2.eval s.subst operands)
  | .constant cls args name => do
    let s ← specialize h cls args
    let c ← s.definition.constants.find? fun c => c.1 = name
    pure (c.2.eval s.subst [])
  | .sizeOf cls args => (specialize h cls args).map fun s => s.layout.size
  | .variable name args => do
    let v ← h.variables.find? fun v => v.1 = name
    pure (v.2.eval (positional args) [])
  | .deduceField cls arg => do
    let g ← h.guides.find? fun g => g.cls = cls && fits g.takes [arg]
    let bound ← unifyAll g.takes [arg] []
    let s ← specialize h cls (g.args.map (apply bound))
    let f ← s.layout.head?
    pure f.ty.size
  | .concept name t => do
    let c ← h.concepts.find? fun c => c.1 = name
    pure (if satisfied c.2 t then 1 else 0)
  | .store name args => do
    match ← expand h name args with
    | .ptr (.const _) => none
    | .ptr _ => some 1
    | _ => none

/-- A rebuilt client's use: it must compile, and what it imports must link. -/
def outcome (r : Release) (u : Use) : Option Int :=
  match import? r.header u with
  | none => compute r.header u
  | some need => if serves (exports r) need then compute r.header u else none

structure TmplEdit where
  cls : String
  edit : String
  old : Release
  new : Release
  uses : List Use

def imports (h : Header) (uses : List Use) : List (Symbol × Contract) :=
  uses.filterMap (import? h)

def TmplEdit.row (e : TmplEdit) : Row where
  cls := e.cls
  edit := e.edit
  old := oldClient (imports e.old.header e.uses) (exports e.new)
  rebuilt := rebuilt (e.uses.map (outcome e.old)) (e.uses.map (outcome e.new))

/-- Every call passes the exact type where a parameter names no template
parameter: a conversion there is not modelled. -/
def Header.exact (h : Header) : Use → Bool
  | .call name args => (h.functions.filter fun f => f.name = name).all fun f =>
    ((f.patterns args.length).zip args).all fun (p, a) =>
      p.1.dependent || p.1.adjusted = a.1
  | _ => true

/-- The old source uses the old release, compiles, links and runs against it,
and the new header's own declarations are valid. -/
def TmplEdit.wellFormed (e : TmplEdit) : Bool :=
  !e.uses.isEmpty && e.uses.all (fun u => (outcome e.old u).isSome) &&
  e.uses.all (fun u => e.old.header.exact u && e.new.header.exact u) &&
  oldClient (imports e.old.header e.uses) (exports e.old) = .keeps &&
  [e.old, e.new].all fun r =>
    r.header.protos.all (fun p => (protoSymbol r.header p.name p.takes).isSome) &&
    r.instances.all fun i => (specialize r.header i.1 i.2).isSome

/-! ## General rules -/

/-- A client that imports nothing keeps running with any new library. -/
theorem own_copy_keeps (h : Header) (uses : List Use) (new : Library Symbol Contract)
    (none_ : ∀ u ∈ uses, import? h u = none) :
    oldClient (imports h uses) new = .keeps := by
  have : imports h uses = [] := by
    unfold imports
    exact List.filterMap_eq_nil_iff.mpr none_
  rw [this]; rfl

/-- A function template that is not viable for a call never changes it. -/
theorem nonviable_template_is_ignored (h : Header) (f : FnT) (name : String)
    (args : List Term) (no : (f.name = name) → viable h args f = false) :
    pick { h with functions := h.functions ++ [f] } name args = pick h name args := by
  have same : ∀ g, viable { h with functions := h.functions ++ [f] } args g =
      viable h args g := fun g => rfl
  have cs : candidates { h with functions := h.functions ++ [f] } name args =
      candidates h name args := by
    unfold candidates
    simp only [List.filter_append, funext same]
    by_cases n : f.name = name
    · simp [n, no n]
    · simp [n]
  unfold pick
  rw [cs]

/-- A specialization that does not fit the arguments never changes them. -/
theorem unfitting_specialization_is_ignored (c : ClassT) (s : Pattern)
    (args : List Term) (no : fits s.form args = false) :
    select { c with specs := c.specs ++ [s] } args = select c args := by
  unfold select
  simp [List.filter_append, no]

theorem fits_itself_var (i : Nat) (t : Term) : fits [.var i] [t] = true := by
  simp [fits, unifyAll, unify, Subst.get]

/-- The only fitting specialization replaces the primary template. -/
theorem only_specialization_is_chosen (c : ClassT) (s : Pattern) (args : List Term)
    (b : Subst) (first : c.specs.filter (fun s => fits s.form args) = [])
    (yes : unifyAll s.form args [] = some b) :
    select { c with specs := c.specs ++ [s] } args = some (s, b) := by
  have f : fits s.form args = true := by simp [fits, yes]
  unfold select
  simp [List.filter_append, first, f, mostSpecialized, unique, yes]

/-- **Two specializations of the same form are ambiguous**, and so is every
pair that fits with neither more specialized: the use is ill-formed. -/
theorem equally_specialized_is_ambiguous {α : Type} [DecidableEq α] (form : α → List Term)
    (a b : α) (ne : a ≠ b) (ab : moreSpecialized (form a) (form b) = false)
    (ba : moreSpecialized (form b) (form a) = false) :
    mostSpecialized form [a, b] = none := by
  simp [mostSpecialized, unique, ne, ne.symm, ab, ba]

/-- Without a fitting specialization the primary template is used. -/
theorem primary_is_the_fallback (c : ClassT) (args : List Term)
    (no : c.specs.filter (fun s => fits s.form args) = []) :
    select c args = some (c.primary, positional args) := by
  unfold select; rw [no]

/-- A symbol names one slot per parameter. -/
theorem complete_length (ps : List Param) : ∀ (args : List Term) (slots : List Slot),
    complete ps args = some slots → slots.length = ps.length := by
  induction ps with
  | nil => intro args slots e; cases args <;> simp [complete] at e; subst e; rfl
  | cons p ps ih =>
    intro args slots e
    unfold complete at e
    split at e
    · split at e
      · rename_i ok
        have : ps = [] := by
          simp only [Bool.and_eq_true, List.isEmpty_iff] at ok; exact ok.1
        cases e; simp [this]
      · cases e
    · split at e
      · rename_i a rest
        split at e
        · obtain ⟨r, hr, rfl⟩ := Option.map_eq_some'.mp e
          simp [ih rest r hr]
        · cases e
      · obtain ⟨d, _, e⟩ := Option.bind_eq_some.mp e
        obtain ⟨r, hr, rfl⟩ := Option.map_eq_some'.mp e
        simp [ih [] r hr]

/-- Another number of parameters is another symbol, a defaulted one included. -/
theorem parameter_count_changes_symbol (old new : List Param) (args args' : List Term)
    (s s' : List Slot) (n : old.length ≠ new.length)
    (a : complete old args = some s) (b : complete new args' = some s') : s ≠ s' := by
  intro same
  apply n
  rw [← complete_length old args s a, ← complete_length new args' s' b, same]

/-- A pack of one argument is not that argument in a symbol. -/
theorem pack_changes_symbol (t : Term) (ts : List Term) (rest rest' : List Slot) :
    Slot.one t :: rest ≠ Slot.pack ts :: rest' := by
  intro e; cases e

/-- When a use writes every argument, no default is read. -/
theorem written_arguments_ignore_defaults (ps : List Param) :
    ∀ args : List Term, args.length = ps.length →
      complete (ps.map fun p => { p with default := none }) args = complete ps args := by
  induction ps with
  | nil => intro args _; cases args <;> rfl
  | cons p ps ih =>
    intro args n
    cases args with
    | nil => simp at n
    | cons a rest =>
      have := ih rest (by simpa using n)
      have last : (ps.map fun p => { p with default := none }).isEmpty = ps.isEmpty := by
        cases ps <;> rfl
      simp only [List.map_cons, complete, this, last]

/-- An alias is its target: two that expand alike give one symbol. -/
theorem alias_is_transparent (h h' : Header) (a a' : String) (args args' : List Term)
    (same : expand h a args = expand h' a' args') :
    resolve h (.alias a args) = resolve h' (.alias a' args') := by
  simp [resolve, same]

/-- An added atom only excludes types. -/
theorem added_atoms_tighten (as more : List Atom) (t : Term)
    (ok : satisfied (as ++ more) t = true) : satisfied as t = true := by
  simp only [satisfied, List.all_append, Bool.and_eq_true] at ok
  exact ok.1

theorem lower_maximum_tightens (n m : Nat) (le : n ≤ m) (t : Term)
    (ok : satisfied [.maxSize n] t = true) : satisfied [.maxSize m] t = true := by
  simp only [satisfied, List.all_cons, List.all_nil, Bool.and_true, Atom.holds,
    decide_eq_true_eq] at *
  exact Nat.le_trans ok le

theorem lower_minimum_relaxes (n m : Nat) (le : n ≤ m) (t : Term)
    (ok : satisfied [.minSize m] t = true) : satisfied [.minSize n] t = true := by
  simp only [satisfied, List.all_cons, List.all_nil, Bool.and_true, Atom.holds,
    decide_eq_true_eq] at *
  exact Nat.le_trans le ok

/-- More explicit instantiations in the library never disturb a linked client. -/
theorem added_instances_keep (needs : List (Symbol × Contract)) (r : Release)
    (more : List (String × List Term)) (linked : oldClient needs (exports r) = .keeps) :
    oldClient needs (exports { r with instances := r.instances ++ more }) = .keeps := by
  have : exports { r with instances := r.instances ++ more } =
      exports r ++ more.flatMap (exportsOfInstance r.header) := by
    simp [exports, List.flatMap_append, List.append_assoc]
  rw [this]
  exact adding_exports_keeps needs _ _ linked

/-- An imported member whose class got another layout breaks its old client:
the symbol names the arguments, not the members. -/
theorem relayout_breaks (needs : List (Symbol × Contract)) (new : Library Symbol Contract)
    (s : Symbol) (was now : Layout) (used : (s, [was]) ∈ needs)
    (binds : bind new s = some [now]) (ne : now ≠ was) :
    oldClient needs new = .breaks :=
  changed_contract_breaks needs new (s, [was]) [now] used binds (by simpa using ne)

/-- An `extern template` the library stops defining breaks its old client. -/
theorem withdrawn_instance_breaks (h : Header) (uses : List Use) (u : Use)
    (need : Symbol × Contract) (new : Library Symbol Contract) (used : u ∈ uses)
    (needs : import? h u = some need) (gone : bind new need.1 = none) :
    oldClient (imports h uses) new = .breaks :=
  missing_symbol_breaks _ new need (List.mem_filterMap.mpr ⟨u, used, needs⟩) gone

end AbiLean.ApiBasis.Templates
