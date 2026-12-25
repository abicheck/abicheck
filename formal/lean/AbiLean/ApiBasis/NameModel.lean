import AbiLean.ApiBasis.Function

/-!
# Scopes, names and class facts of a C++ header

A header declares functions and classes under full paths and lets a caller
write other names for them: an inline namespace, a using-declaration, a
using-directive and a namespace alias. Name lookup turns the written name into
declared paths; only the declared path is mangled.
-/
namespace AbiLean.ApiBasis.Names

abbrev Scope := List String

inductive Attr where
  /-- Promises the caller's optimizer uses. -/
  | noreturn | valueOnly | freshBlock
  /-- Requests for a warning: at every use, at a call whose result is dropped,
  and at a call whose arguments are not what its format string asks for. -/
  | deprecated | nodiscard | format
  /-- The one attribute a mangled name holds (Itanium 5.1.4). -/
  | abiTag (tag : String)
  deriving DecidableEq, Repr

/-- What a call of the definition does. -/
structure Behaviour where
  returns : Bool := true
  /-- The result depends on the arguments alone and nothing is written. -/
  valueOnly : Bool := true
  /-- The result is a block no other pointer reaches. -/
  freshBlock : Bool := true
  deriving DecidableEq, Repr

structure Decl where
  fn : Fn
  attrs : List Attr := []
  does : Behaviour := {}
  /-- `= 0`: the class is abstract and the function needs no definition. -/
  isPure : Bool := false
  /-- The class whose body holds the only declaration, a friend's. -/
  friendOf : Option Scope := none
  variadic : Bool := false
  deriving DecidableEq, Repr

structure Field where
  name : String
  ty : Ty := .int
  access : Access := .pub
  isConst : Bool := false
  isVolatile : Bool := false
  isMutable : Bool := false
  init : Option Int := none
  deriving DecidableEq, Repr

structure Cls where
  path : Scope
  key : String := "struct"
  bases : List Scope := []
  fields : List Field := []
  isFinal : Bool := false
  friends : List Scope := []
  attrs : List Attr := []
  deriving DecidableEq, Repr

structure Header where
  classes : List Cls := []
  decls : List Decl := []
  inlineNs : List Scope := []
  /-- `(name introduced, name it stands for)`. -/
  usings : List (Scope × Scope) := []
  directives : List (Scope × Scope) := []
  aliases : List (Scope × Scope) := []

/-! ## Lookup -/

def Decl.path (d : Decl) : Scope := d.fn.scope ++ [d.fn.name]

/-- Declared where ordinary lookup looks: a friend's own declaration is not. -/
def declared (h : Header) (p : Scope) : Bool :=
  h.classes.any (·.path = p) || h.decls.any fun d => d.path = p && d.friendOf.isNone

def unalias (h : Header) (p : Scope) : Scope :=
  match h.aliases.find? fun a => a.1.isPrefixOf p with
  | some a => a.2 ++ p.drop a.1.length
  | none => p

/-- The declared paths a written qualified name denotes ([namespace.qual]): the
scope's own declarations, its using-declarations and inline namespaces, and
only when those have none, the namespaces its using-directives nominate. -/
def denotes (h : Header) : Nat → Scope → List Scope
  | 0, _ => []
  | n + 1, written =>
    let p := unalias h written
    let within (s : Scope) := s ++ [p.getLastD ""]
    let own := if declared h p then [p] else []
    let introduced := (h.usings.filter (·.1 = p)).flatMap fun u => denotes h n u.2
    let inlined := (h.inlineNs.filter (·.dropLast = p.dropLast)).flatMap fun s =>
      denotes h n (within s)
    match own ++ introduced ++ inlined with
    | [] => (h.directives.filter (·.1 = p.dropLast)).flatMap fun d => denotes h n (within d.2)
    | found => found

/-- Deeper than any chain of names in a row. -/
def depth : Nat := 4

def classAt (h : Header) (written : Scope) : Option Cls :=
  h.classes.find? fun c => (denotes h depth written).contains c.path

def constructor : String := "{ctor}"

/-- Member lookup ([class.member.lookup]): a class's own declarations and
using-declarations of the name hide every base member. -/
def members (h : Header) : Nat → Scope → String → List Decl
  | 0, _, _ => []
  | n + 1, c, name =>
    let own := h.decls.filter fun d => d.path = c ++ [name] && d.friendOf.isNone
    let introduced := (h.usings.filter (·.1 = c ++ [name])).flatMap fun u =>
      members h n u.2.dropLast name
    if !(own ++ introduced).isEmpty then own ++ introduced
    else if name = constructor then []
    else match h.classes.find? (·.path = c) with
      | none => []
      | some k => k.bases.flatMap fun b => members h n b name

/-! ## Layout -/

def width : Ty → Nat
  | .void | .named _ => 0
  | .bool | .char => 1
  | .int => 4
  | .const t => width t
  | _ => 8

structure Layout where
  offsets : List (String × Nat) := []
  /-- The bytes data occupies, without the tail padding. -/
  used : Nat := 0
  align : Nat := 1
  deriving DecidableEq, Repr

def roundUp (n a : Nat) : Nat := (n + a - 1) / a * a

def Layout.size (l : Layout) : Nat := roundUp l.used l.align

def Layout.place (l : Layout) (name : String) (w : Nat) : Layout :=
  let at_ := roundUp l.used w
  { offsets := l.offsets ++ [(name, at_)], used := at_ + w, align := max l.align w }

/-- A POD for the purpose of layout (Itanium 1.1): only such a base keeps its
tail padding to itself. -/
def podForLayout (c : Cls) : Bool :=
  c.bases.isEmpty && c.fields.all (·.access = .pub)

def Layout.addBase (l base : Layout) (pod : Bool) : Layout :=
  let at_ := roundUp l.used base.align
  { offsets := l.offsets ++ base.offsets.map fun (n, o) => (n, at_ + o)
    used := at_ + if pod then base.size else base.used
    align := max l.align base.align }

def layout (h : Header) : Nat → Cls → Layout
  | 0, _ => {}
  | n + 1, c =>
    let bases := c.bases.foldl (init := ({} : Layout)) fun l b =>
      match h.classes.find? (·.path = b) with
      | some k => l.addBase (layout h n k) (podForLayout k)
      | none => l
    c.fields.foldl (fun l f => l.place f.name (width f.ty)) bases

/-! ## Symbols and what a compiled call relies on -/

def pathText (p : Scope) : String := "::".intercalate p

def tagText (attrs : List Attr) : String :=
  String.join (attrs.map fun | .abiTag t => s!"[abi:{t}]" | _ => "")

/-- The class a type is, or points or refers to. -/
def classOf : Ty → Option String
  | .named n => some n
  | .ptr t | .ref t | .rref t | .const t => classOf t
  | _ => none

def mangledClass (h : Header) (n : String) : String :=
  match h.classes.find? fun c => pathText c.path = n with
  | some c => n ++ tagText c.attrs
  | none => n

def mangled (h : Header) : Ty → Ty
  | .named n => .named (mangledClass h n)
  | .ptr t => .ptr (mangled h t)
  | .ref t => .ref (mangled h t)
  | .rref t => .rref (mangled h t)
  | .const t => .const (mangled h t)
  | t => t

def symbol (h : Header) (d : Decl) : Sym :=
  { d.fn.sym with params := d.fn.sym.params.map (mangled h) }

structure Relied where
  call : Contract
  /-- The records the two sides share: the object and the class parameters. -/
  records : List (Layout × Nat)
  does : Behaviour
  deriving DecidableEq, Repr

def relied (h : Header) (d : Decl) : Relied :=
  let shared := (pathText d.fn.scope :: d.fn.params.filterMap classOf).filterMap fun n =>
    (h.classes.find? fun c => pathText c.path = n).map fun c =>
      let l := layout h depth c
      (l, l.size)
  ⟨d.fn.contract, shared, d.does⟩

def exportsOf (h : Header) : Library Sym Relied :=
  (h.decls.filter fun d => d.fn.placement = .library && !d.isPure).map fun d =>
    (symbol h d, relied h d)

/-! ## The client -/

inductive Given where
  | value (a : Arg)
  /-- An object of the class this name denotes. -/
  | object (written : Scope)
  /-- A format string that asks for these arguments. -/
  | text (asks : List Ty)

inductive Use where
  /-- `a::b::f(args)`. -/
  | call (written : Scope) (args : List Given) (dropped : Bool := false)
  /-- `f(args)`: also found through the arguments ([basic.lookup.argdep]). -/
  | unqualified (name : String) (args : List Given)
  | method (cls : Scope) (name : String) (args : List Given) (dropped : Bool := false)
  | construct (cls : Scope) (args : List Given)
  /-- An object whose braces give the first `known` elements. -/
  | aggregate (cls : Scope) (known : Nat := 0)
  /-- `struct Mine : T {}`. -/
  | derive (cls : Scope)
  | read (cls : Scope) (field : String)
  /-- `o.f = v`, on a const object or not. -/
  | write (cls : Scope) (field : String) (constObject : Bool)
  /-- `int *p = &o.f`. -/
  | pointer (cls : Scope) (field : String)
  /-- The client defines class `mine`, whose members read `cls::field`. -/
  | befriended (mine cls : Scope) (field : String)

def given (h : Header) : Given → Arg
  | .value a => a
  | .object w =>
    { ty := .named (((classAt h w).map (pathText ·.path)).getD "?"), lvalue := true }
  | .text _ => { ty := .ptr (.const .char) }

/-- The best viable declaration, by the ranking of `Function`. -/
def pick (found : List Decl) (args : List Arg) (o : Option Object) : Option Decl :=
  let candidates := found.eraseDups.filterMap fun d =>
    (viable o (if d.variadic then args.take d.fn.params.length else args) d.fn).map fun r => (r, d)
  match candidates.filter fun c =>
      candidates.all fun d => c = d || better (c.1, c.2.fn) (d.1, d.2.fn) with
  | [c] => some c.2
  | _ => none

/-- Friends of an argument's class and functions of its namespace. -/
def associated (h : Header) (name : String) (args : List Arg) : List Decl :=
  let owners := h.classes.filter fun c =>
    args.any fun a => classOf a.ty = some (pathText c.path)
  h.decls.filter fun d => d.fn.name = name && owners.any fun c =>
    d.fn.scope = c.path.dropLast && (d.friendOf.isNone || d.friendOf = some c.path)

def at_ (h : Header) (written : Scope) : List Decl :=
  let paths := denotes h depth written
  h.decls.filter fun d => d.friendOf.isNone && paths.contains d.path

/-- The declaration a use selects; `mine` are the client's own functions. -/
def chosen (h : Header) (mine : List Decl) : Use → Option Decl
  | .call w args _ => pick (at_ h w) (args.map (given h)) none
  | .unqualified name args =>
    let args := args.map (given h)
    pick (mine.filter (·.fn.name = name) ++ at_ h [name] ++ associated h name args) args none
  | .method c name args _ =>
    (classAt h c).bind fun k => pick (members h depth k.path name) (args.map (given h)) (some {})
  | .construct c args =>
    (classAt h c).bind fun k =>
      pick (members h depth k.path constructor) (args.map (given h)) (some {})
  | _ => none

def isAbstract (h : Header) (c : Cls) : Bool :=
  h.decls.any fun d => d.isPure && d.fn.scope = c.path

/-- An attribute states what the definition does not do. -/
def violated (d : Decl) : Bool :=
  d.attrs.any fun
    | .noreturn => d.does.returns
    | .valueOnly => !d.does.valueOnly
    | .freshBlock => !d.does.freshBlock
    | _ => false

/-- The arguments after a format string are not what it asks for. -/
def misfits : List Given → Bool
  | [] => false
  | .text asks :: rest =>
    (rest.filterMap fun | .value a => some a.ty | _ => none) != asks
  | _ :: rest => misfits rest

def warns (h : Header) (args : List Given) (dropped : Bool) (d : Decl) : Bool :=
  let of (n : String) := (h.classes.find? fun c => pathText c.path = n).elim [] (·.attrs)
  d.attrs.contains .deprecated || (of (pathText d.fn.scope)).contains .deprecated ||
    (dropped && (d.attrs.contains .nodiscard ||
      ((classOf d.fn.ret).elim [] of).contains .nodiscard)) ||
    (d.attrs.contains .format && misfits args)

/-- The result of a call. With `strict` (`-Werror`) a warning is an error. Code
optimized on a false promise has some other result. -/
def called (h : Header) (strict : Bool) (args : List Given) (dropped : Bool) (d : Decl) :
    Option Int :=
  if !usable d.fn || (strict && warns h args dropped d) then none
  else some (d.fn.value + defaulted d.fn (min args.length d.fn.params.length) +
    if violated d then 1 else 0)

def fieldOf (h : Header) (c : Scope) (name : String) : Option (Cls × Field) :=
  (classAt h c).bind fun k => (k.fields.find? (·.name = name)).map fun f => (k, f)

def evaluateUse (h : Header) (mine : List Decl) (strict : Bool) (u : Use) : Option Int :=
  match u with
  | .call _ args dropped | .method _ _ args dropped =>
    (chosen h mine u).bind (called h strict args dropped)
  | .unqualified _ args => (chosen h mine u).bind (called h strict args false)
  | .construct c args =>
    if (classAt h c).any (isAbstract h) then none
    else (chosen h mine u).bind (called h strict args false)
  | .aggregate c known => (classAt h c).bind fun k =>
    if isAbstract h k then none
    else some ((k.fields.drop known).foldl (fun sum f => sum + f.init.getD 0) 0)
  | .derive c => (classAt h c).bind fun k => if k.isFinal then none else some 0
  | .read c f => (fieldOf h c f).bind fun (_, x) => if x.access = .pub then some 0 else none
  | .write c f constObject => (fieldOf h c f).bind fun (_, x) =>
    if x.access = .pub && !x.isConst && (!constObject || x.isMutable) then some 0 else none
  | .pointer c f => (fieldOf h c f).bind fun (_, x) =>
    if x.access = .pub && !x.isConst && !x.isVolatile then some 0 else none
  | .befriended mine c f => (fieldOf h c f).bind fun (k, x) =>
    if h.classes.any (·.path = mine) then none  -- a second definition
    else if x.access = .pub || k.friends.contains mine then some 0 else none

def importsOf (h : Header) (mine : List Decl) (uses : List Use) : List (Sym × Relied) :=
  uses.filterMap fun u => (chosen h mine u).bind fun d =>
    if d.fn.placement = .library then some (symbol h d, relied h d) else none

structure NameEdit where
  cls : String
  edit : String
  old : Header
  new : Header
  uses : List Use
  /-- Functions the client defines. -/
  mine : List Decl := []

def NameEdit.outcomes (e : NameEdit) (strict : Bool) : List (Option Int) × List (Option Int) :=
  (e.uses.map (evaluateUse e.old e.mine strict), e.uses.map (evaluateUse e.new e.mine strict))

def NameEdit.oldOutcome (e : NameEdit) : OldClient :=
  oldClient (importsOf e.old e.mine e.uses) (exportsOf e.new)

def NameEdit.row (e : NameEdit) : Row :=
  { cls := e.cls, edit := e.edit, old := e.oldOutcome
    rebuilt := rebuilt (e.outcomes false).1 (e.outcomes false).2 }

/-- The old source is a valid client of the old release. -/
def NameEdit.wellFormed (e : NameEdit) : Bool :=
  (e.outcomes false).1.all Option.isSome &&
    decide (oldClient (importsOf e.old e.mine e.uses) (exportsOf e.old) = .keeps)

/-! ## The rules, for every header -/

/-- An attribute on a function is in neither its symbol nor what a compiled
call relies on: adding or removing one keeps every old client. -/
theorem attributes_not_mangled (h : Header) (d : Decl) (a : List Attr) :
    symbol h { d with attrs := a } = symbol h d := rfl
theorem attributes_not_relied (h : Header) (d : Decl) (a : List Attr) :
    relied h { d with attrs := a } = relied h d := rfl

/-- So whatever attributes a release adds to its functions or drops from them,
it exports the same library, and every old client keeps running. -/
theorem attribute_edits_keep_exports (h : Header) (a : Decl → List Attr) :
    exportsOf { h with decls := h.decls.map fun d => { d with attrs := a d } } = exportsOf h := by
  have names : ∀ t, mangled { h with decls := h.decls.map fun d => { d with attrs := a d } } t
      = mangled h t := by
    intro t; induction t <;> simp_all [mangled, mangledClass]
  have place : ∀ n c, layout { h with decls := h.decls.map fun d => { d with attrs := a d } } n c
      = layout h n c := by
    intro n; induction n <;> intro c <;> simp_all [layout]
  simp [exportsOf, List.filter_map, List.map_map, Function.comp_def, symbol, relied,
    funext names, place]

/-- A promise the definition keeps changes no result. -/
theorem kept_promises_change_nothing (h : Header) (d : Decl) (a : List Attr)
    (args : List Given) (dropped : Bool)
    (kept : violated { d with attrs := a } = false) (before : violated d = false) :
    called h false args dropped { d with attrs := a } = called h false args dropped d := by
  simp [called, kept, before]

/-- `noreturn` on a function that returns, or a value attribute on one that
writes, gives a rebuilt caller another result. -/
theorem broken_promise_differs (h : Header) (d : Decl) (a : List Attr)
    (args : List Given) (dropped : Bool) (use : usable d.fn = true)
    (broken : violated { d with attrs := a } = true) (before : violated d = false) :
    called h false args dropped { d with attrs := a } ≠ called h false args dropped d := by
  simp [called, use, broken, before]
  omega

/-- A warning rejects a client only where warnings are errors. -/
theorem warning_rejects_iff_strict (h : Header) (d : Decl) (args : List Given)
    (dropped strict : Bool) (use : usable d.fn = true) (w : warns h args dropped d = true) :
    called h strict args dropped d = none ↔ strict = true := by
  cases strict <;> simp [called, use, w]

/-- Every component of the declared scope is mangled, an inline namespace too:
declaring the function in another scope removes the old symbol. -/
theorem scope_mangled (h h' : Header) (d : Decl) (s : Scope) (ne : s ≠ d.fn.scope) :
    symbol h' { d with fn := { d.fn with scope := s } } ≠ symbol h d := by
  intro eq
  exact ne (congrArg Sym.scope eq)

/-- What the header says about names alone, mangles nothing. -/
theorem names_not_mangled (h : Header) (d : Decl) (i : List Scope)
    (u ds a : List (Scope × Scope)) :
    symbol { h with inlineNs := i, usings := u, directives := ds, aliases := a } d
      = symbol h d := by
  have cls : ∀ t, mangled { h with inlineNs := i, usings := u, directives := ds, aliases := a } t
      = mangled h t := by
    intro t; induction t <;> simp_all [mangled, mangledClass]
  simp [symbol, funext cls]

/-- `final` forbids the client's derived class, whatever else the class says. -/
theorem final_rejects_derived (h : Header) (mine : List Decl) (strict : Bool) (w : Scope)
    (c : Cls) (found : classAt h w = some c) (f : c.isFinal = true) :
    evaluateUse h mine strict (.derive w) = none := by
  simp [evaluateUse, found, f]

theorem abstract_rejects_object (h : Header) (mine : List Decl) (strict : Bool) (w : Scope)
    (args : List Given) (known : Nat) (c : Cls) (found : classAt h w = some c)
    (pure : isAbstract h c = true) :
    evaluateUse h mine strict (.construct w args) = none
      ∧ evaluateUse h mine strict (.aggregate w known) = none := by
  simp [evaluateUse, found, pure]

/-- Data of a class a caller can only name differently: a member's cv, access,
`mutable` and initializer do not place it. -/
theorem qualifiers_do_not_place (l : Layout) (f : Field) (a : Access) (c v m : Bool)
    (i : Option Int) :
    let g := { f with access := a, isConst := c, isVolatile := v, isMutable := m, init := i }
    l.place g.name (width g.ty) = l.place f.name (width f.ty) := rfl

/-- Only a non-POD base gives its tail padding away, and only a base with some. -/
theorem tail_padding_reused_iff (l base : Layout) (h : base.used ≤ base.size) :
    (l.addBase base false).used < (l.addBase base true).used ↔ base.used ≠ base.size := by
  simp [Layout.addBase]; omega

/-- A class's own declaration of a name hides every base member of it. -/
theorem own_member_hides_bases (h : Header) (n : Nat) (c : Scope) (name : String)
    (d : Decl) (rest : List Decl)
    (own : (h.decls.filter fun d => d.path = c ++ [name] && d.friendOf.isNone) = d :: rest)
    (noUsing : h.usings.filter (·.1 = c ++ [name]) = []) :
    members h (n + 1) c name = d :: rest := by
  simp [members, own, noUsing]

/-- A function only friends declare is not found by its qualified name. -/
theorem hidden_friend_needs_argument (h : Header) (mine : List Decl) (strict : Bool)
    (w : Scope) (args : List Given) (dropped : Bool)
    (friends : ∀ d ∈ h.decls, d.friendOf.isSome = true) :
    evaluateUse h mine strict (.call w args dropped) = none := by
  have none_ : at_ h w = [] := by
    simp only [at_, List.filter_eq_nil_iff]
    intro d hd
    have := friends d hd
    cases f : d.friendOf <;> simp_all
  have nothing : ∀ args, pick [] args none = none := fun _ => rfl
  simp [evaluateUse, chosen, none_, nothing]

/-- A release that keeps every export keeps every client, whatever names its
headers add or drop. -/
theorem same_exports_keep (old new : Header) (mine : List Decl) (uses : List Use)
    (linked : oldClient (importsOf old mine uses) (exportsOf old) = .keeps)
    (more : Library Sym Relied) (same : exportsOf new = exportsOf old ++ more) :
    oldClient (importsOf old mine uses) (exportsOf new) = .keeps :=
  same ▸ adding_exports_keeps _ _ _ linked

end AbiLean.ApiBasis.Names
