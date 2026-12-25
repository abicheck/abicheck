import AbiLean.ApiBasis.Function
import AbiLean.ApiBasis.Layout.Interface
import AbiLean.FuncFragment

/-!
# Free functions and the symbols that export them

`AbiLean.ApiBasis.Fn` gives the C++ declaration, its mangled name and overload
resolution. This module adds what a free function also has: C language
linkage, whose symbol says nothing but the name; the registers its arguments
arrive in (`AbiLean.FuncFragment.locAt`); `...`; the calling convention; and
the ELF facts of the export (version nodes, visibility, binding, type).
-/
namespace AbiLean.ApiBasis.Export
open AbiLean.FuncFragment (Cls Rep locAt)

/-- The register class and representation of a scalar argument. -/
def scalar : Ty → FuncFragment.Ty
  | .double => .dbl
  | .long => .long
  | .ptr _ | .ref _ | .rref _ | .named _ => .ptr
  | .const t => scalar t
  | _ => .int

/-- The type without any cv: what the two sides must agree a value is. -/
def bare : Ty → Ty
  | .ptr t => .ptr (bare t)
  | .ref t => .ref (bare t)
  | .rref t => .rref (bare t)
  | .const t => bare t
  | t => t

inductive Convention where
  | sysv | ms
  deriving DecidableEq, Repr

structure Func where
  decl : Fn
  /-- `extern "C"`, or a C header. -/
  cLinkage : Bool := false
  variadic : Bool := false
  convention : Convention := .sysv
  /-- Declared in the public header. -/
  declared : Bool := true
  /-- The library has a definition and exports it. -/
  exported : Bool := true
  /-- The version nodes the symbol is provided in, the default one first. -/
  nodes : List String := []
  weak : Bool := false
  ifunc : Bool := false
  /-- Contract attributes such as `nonnull`, by name. -/
  attributes : List String := []
  /-- What the definition imports. -/
  imports : List String := []
  deriving DecidableEq, Repr

abbrev Header := List Func

inductive Name where
  | c (name : String)
  | cxx (sym : Sym) (variadic : Bool)
  deriving DecidableEq, Repr

def Func.name (f : Func) : Name :=
  if f.cLinkage then .c f.decl.name else .cxx f.decl.sym f.variadic

/-- One argument: its register, its form there, and what it is. -/
structure Place where
  register : Option (Cls × Nat)
  rep : Rep
  type : Ty
  deriving DecidableEq, Repr

structure Contract where
  args : List Place
  result : Ty
  variadic : Bool
  convention : Convention
  deriving DecidableEq, Repr

def places (ps : List Ty) : List Place :=
  (List.range ps.length).zipWith (fun k t => ⟨locAt (ps.map scalar) k, (scalar t).rep, bare t⟩) ps

def Func.contract (f : Func) : Contract :=
  ⟨places f.decl.params, bare f.decl.ret, f.variadic, f.convention⟩

/-- A symbol reference: the name, and the version node it was linked to. -/
structure Key where
  name : Name
  node : Option String
  deriving DecidableEq, Repr

/-- The symbols a function's definition puts in the dynamic table. -/
def Func.symbols (f : Func) : List Key :=
  if !f.exported || f.decl.placement ≠ .library then []
  else if f.nodes.isEmpty then [⟨f.name, none⟩]
  else f.nodes.map fun n => ⟨f.name, some n⟩

def given : ApiBasis.Use → List Arg
  | .call _ _ args _ _ _ => args
  | .noexceptOf _ _ args _ => args

/-- The declaration a use sees: `...` takes each argument as it is. -/
def Func.seen (f : Func) (u : ApiBasis.Use) : Fn :=
  if f.variadic then
    { f.decl with params :=
        f.decl.params ++ ((given u).drop f.decl.params.length).map (·.ty) }
  else f.decl

def header (h : Header) (u : ApiBasis.Use) : List Fn :=
  (h.filter (·.declared)).map (·.seen u)

def used (h : Header) (u : ApiBasis.Use) : Option Func :=
  (chosen (header h u) u).bind fun f => h.find? fun g => g.declared && g.seen u = f

def holds (h : Header) : ApiBasis.Use → List (Key × Contract)
  | .noexceptOf .. => []
  | u => match used h u with
    | some f => (f.symbols.take 1).map fun k => (k, f.contract)
    | none => []

def provides (h : Header) (k : Key) : Option Contract :=
  (h.find? fun f => f.symbols.contains k).map (·.contract)

/-- Compile, then link: a call to a declared function needs a definition. -/
def run (h : Header) (u : ApiBasis.Use) : Option Int :=
  match u, used h u with
  | .call .., some f =>
    if f.decl.placement = .library && f.symbols.isEmpty then none
    else evaluate (header h u) u
  | _, _ => evaluate (header h u) u

def iface : Interface Header where
  Use := ApiBasis.Use
  Key := Key
  Answer := Contract
  Result := Int
  holds := holds
  provides := provides
  run := run

/-! ## Rules for every function -/

/-- What an edit must leave alone for no built client to notice it: the
symbols and the contract. -/
theorem same_symbols_and_contract_provide (f g : Func) (rest : Header)
    (symbols : g.symbols = f.symbols) (contract : g.contract = f.contract) (k : Key) :
    provides (g :: rest) k = provides (f :: rest) k := by
  simp only [provides, List.find?_cons, symbols]
  split <;> simp [contract]

/-- **Attributes, parameter names, defaults, `noexcept`, binding, symbol type
and body are in neither**: every client keeps, whatever else it uses. -/
theorem not_in_symbol_or_contract (f : Func) (rest : Header) (names : List String)
    (defaults : List Int) (ne weak ifunc : Bool) (attributes imports : List String)
    (us : List ApiBasis.Use) (sound : iface.Sound (f :: rest) us) :
    iface.old (f :: rest)
      ({ f with weak, ifunc, attributes, imports,
                decl := { f.decl with paramNames := names, defaults, isNoexcept := ne } } :: rest)
      us = .keeps :=
  iface.same_library_keeps _ _
    (fun k => by apply same_symbols_and_contract_provide <;> rfl) us sound

/-- **Adding functions keeps every client.** -/
theorem added_functions_keep (h more : Header) (us : List ApiBasis.Use)
    (sound : iface.Sound h us) : iface.old h (h ++ more) us = .keeps := by
  rw [iface.old_keeps_iff]
  intro u hu k hk
  have := sound u hu k hk
  simp only [iface, provides] at this ⊢
  cases f : h.find? (fun f => f.symbols.contains k.1) with
  | none => rw [f] at this; cases this
  | some x => rw [f] at this; rw [List.find?_append, f]; exact this

/-- A client whose symbol is gone does not start. -/
theorem withdrawn_symbol_breaks (o n : Header) (us : List ApiBasis.Use) (u : ApiBasis.Use)
    (k : Key × Contract) (mem : u ∈ us) (held : k ∈ holds o u)
    (gone : ∀ f ∈ n, f.symbols.contains k.1 = false) : iface.old o n us = .breaks :=
  iface.old_breaks_of o n us u k mem held (by
    have : n.find? (fun f => f.symbols.contains k.1) = none :=
      List.find?_eq_none.mpr fun f hf => by rw [gone f hf]; exact Bool.false_ne_true
    show provides n k.1 ≠ _
    simp only [provides, this]
    simp)

/-- **A C symbol names no type**: a function that keeps its name and changes
an argument's register, form or type, its result or its convention is still
found, and called wrongly. -/
theorem c_contract_change_breaks (f g : Func) (us : List ApiBasis.Use) (u : ApiBasis.Use)
    (mem : u ∈ us) (k : Key) (held : (k, f.contract) ∈ holds [f] u)
    (found : g.symbols.contains k = true) (ne : g.contract ≠ f.contract) :
    iface.old [f] [g] us = .breaks :=
  iface.old_breaks_of _ _ us u (k, f.contract) mem held (by
    show provides [g] k ≠ _
    simp only [provides, List.find?_cons, found]
    simpa using ne)

/-- Two arguments of different types that swap places are read as each other. -/
theorem swapped_arguments_differ (f : Func) (a b : Ty) (ne : bare a ≠ bare b)
    (h : f.decl.params = [a, b]) :
    ({ f with decl := { f.decl with params := [b, a] } } : Func).contract ≠ f.contract := by
  intro e
  have := congrArg Contract.args e
  simp only [Func.contract, h, places] at this
  simp only [List.length_cons, List.length_nil, List.range, List.range.loop, List.zipWith,
    List.cons.injEq, Place.mk.injEq] at this
  exact ne this.1.2.2.symm

/-- An added or removed parameter changes the contract of every function. -/
theorem arity_differs (f g : Func) (ne : g.decl.params.length ≠ f.decl.params.length) :
    g.contract ≠ f.contract := by
  intro e
  have := congrArg (List.length ∘ Contract.args) e
  simp [Func.contract, places] at this
  exact ne this

/-- `const` on what a pointer points to is not in a C contract. -/
theorem pointee_const_is_no_contract (t : Ty) : bare (.ptr (.const t)) = bare (.ptr t) := rfl

/-- **A symbol that stays in its old version node keeps the clients linked to
it**, whatever the default node is now. -/
theorem kept_version_node_keeps (f : Func) (nodes : List String) (n : String) (rest : Header)
    (us : List ApiBasis.Use) (ex : f.exported = true) (lib : f.decl.placement = .library)
    (is : n ∈ nodes)
    (only : ∀ u ∈ us, ∀ k ∈ holds (f :: rest) u, k = (⟨f.name, some n⟩, f.contract)) :
    iface.old (f :: rest) ({ f with nodes } :: rest) us = .keeps := by
  rw [iface.old_keeps_iff]
  intro u hu k hk
  rw [only u hu k hk]
  have mem : ({ f with nodes } : Func).symbols.contains ⟨f.name, some n⟩ = true := by
    have ne : nodes.isEmpty = false := by cases nodes with
      | nil => cases is
      | cons a as => rfl
    simp only [Func.symbols, ex, lib, ne]
    simpa [Func.name] using is
  simp only [iface, provides, List.find?_cons, mem]
  rfl

end AbiLean.ApiBasis.Export
