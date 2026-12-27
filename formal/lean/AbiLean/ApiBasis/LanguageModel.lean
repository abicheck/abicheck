import AbiLean.ApiBasis.Core

/-!
# Newer language constructs and what a header file offers

A client is a list of uses. A use of a declaration is well-formed only when
the header still shows the name, the constraints and assertions on the type
hold, and the way it is evaluated is allowed. It imports a symbol only when
the library defines the entity; the symbol is spelled from the declaration
(Itanium C++ ABI 5.1.4) or given by an assembler label.
-/
namespace AbiLean.ApiBasis.Language

inductive Ty where
  | char | int | llong | double | void | text
  /-- a class without data members -/
  | empty
  /-- a class of one `int`; `copied`: some copy or move constructor is not
  deleted, and those are trivial -/
  | handle (copied : Bool)
  deriving DecidableEq, Repr

namespace Ty

/-- Size and alignment in the LP64 data model; every type here is as aligned
as it is large. -/
def size : Ty → Nat
  | .char | .void | .empty => 1
  | .int | .handle _ => 4
  | _ => 8

/-- The register class a value travels in (System V x86-64 3.2.3). -/
inductive Reg where
  | integer | sse | none
  /-- the caller passes an address -/
  | memory
  deriving DecidableEq, Repr

def reg : Ty → Reg
  | .double => .sse
  | .void | .empty => .none
  -- Itanium C++ ABI 1.1: non-trivial for the purposes of calls.
  | .handle copied => if copied then .integer else .memory
  | _ => .integer

end Ty

/-! ## Conditions on a type -/

/-- What a requires-clause, a static assertion or `explicit(...)` says of a
template argument. -/
inductive Cond where
  | always | atLeast (n : Nat) | atMost (n : Nat)
  deriving DecidableEq, Repr

def Cond.holds (t : Ty) : Cond → Bool
  | .always => true
  | .atLeast n => n ≤ t.size
  | .atMost n => t.size ≤ n

/-! ## Layout -/

inductive Extent where
  | one | array (n : Nat)
  /-- `T a[];`, C11 6.7.2.1p18 -/
  | flexible
  deriving DecidableEq, Repr

structure Field where
  name : String
  ty : Ty
  extent : Extent := .one
  /-- `[[no_unique_address]]` -/
  shares : Bool := false
  deriving DecidableEq, Repr

def Field.bytes (f : Field) : Nat :=
  match f.extent with
  | .one => f.ty.size
  | .array n => n * f.ty.size
  | .flexible => 0

def roundUp (n a : Nat) : Nat := (n + a - 1) / a * a

structure Layout where
  size : Nat
  offsets : List (String × Nat)
  deriving DecidableEq, Repr

/-- The first offset from `at_` on that no other empty member of the class has:
two objects of one type have two addresses. -/
def vacant (taken : List Nat) : Nat → Nat → Nat
  | 0, at_ => at_
  | n + 1, at_ => if taken.contains at_ then vacant taken n (at_ + 1) else at_

/-- Itanium C++ ABI 2.4 II: members in order, each at the next multiple of its
alignment. An empty member that may share storage goes to offset 0, or behind
the data where another one has that place; it adds no data. `least` is what the
size must cover, `taken` where the shared empty members are. -/
def place : Nat → Nat → List Nat → List Field → Nat × List (String × Nat)
  | at_, least, _, [] => (Nat.max at_ least, [])
  | at_, least, taken, f :: fs =>
    if f.shares && f.ty == .empty then
      let start := if taken.contains 0 then vacant taken taken.length at_ else 0
      let (e, os) := place at_ (Nat.max least (start + 1)) (start :: taken) fs
      (e, (f.name, start) :: os)
    else
      let start := roundUp at_ f.ty.size
      let (e, os) := place (start + f.bytes) least taken fs
      (e, (f.name, start) :: os)

def layout (fs : List Field) : Layout :=
  let (e, os) := place 0 0 [] fs
  let align := fs.foldl (fun a f => Nat.max a f.ty.size) 1
  ⟨Nat.max 1 (roundUp e align), os⟩

/-! ## Functions -/

/-- How a call is evaluated ([dcl.constexpr], [expr.const]). -/
inductive Mode where
  | anytime | immediate
  deriving DecidableEq, Repr

/-- The object parameter of a member function. -/
inductive Object where
  | implicit (const : Bool) | explicit
  deriving DecidableEq, Repr

inductive Body where
  | value (n : Int) | plus (n : Int) | times (n : Int) | half | capped (n : Int)
  deriving DecidableEq, Repr

/-- A result in halves, so that `7 / 2.0` and `7 / 2` differ. -/
def Body.eval (result : Ty) (x : Int) : Body → Int
  | .value n => 2 * n
  | .plus n => 2 * (x + n)
  | .times n => 2 * (x * n)
  | .half => if result = .double then x else 2 * (x / 2)
  | .capped n => 2 * (if x > n then n else x)

structure Fn where
  name : String
  takes : Ty := .int
  result : Ty := .int
  body : Body
  mode : Mode := .anytime
  /-- the library defines it; otherwise the client compiles it in -/
  exported : Bool := false
  object : Option Object := none
  tags : List String := []
  label : Option String := none
  /-- an object with a call operator, not a function -/
  callable : Bool := false
  /-- for a thread-local object: it holds its value before any code runs, so a
  client reads it without calling its wrapper (Itanium C++ ABI 2.8) -/
  ready : Bool := true
  deriving DecidableEq, Repr

inductive Symbol where
  | label (s : String)
  | mangled (name : String) (tags : List String) (object : Option Object) (takes : Ty)
  deriving DecidableEq, Repr

/-- The type of the result is in no symbol of an ordinary function. -/
def Fn.symbol (f : Fn) : Symbol :=
  match f.label with
  | some s => .label s
  | none => .mangled f.name f.tags f.object f.takes

/-- What caller and library agree on and the symbol does not say: registers,
the records the library reads or writes through a pointer. -/
structure Contract where
  takes : Ty.Reg
  result : Ty.Reg
  ready : Bool := true
  records : List Layout := []
  deriving DecidableEq, Repr

/-! ## Class templates over one type -/

structure Member where
  name : String
  needs : Cond := .always
  value : Int
  deriving DecidableEq, Repr

structure Template where
  name : String
  /-- the requires-clause -/
  needs : Cond := .always
  /-- static assertions in the class -/
  asserts : List Cond := []
  members : List Member := []
  /-- the converting constructor is explicit for these arguments -/
  explicitIf : Option Cond := none
  deriving DecidableEq, Repr

def Template.accepts (t : Template) (a : Ty) : Bool :=
  t.needs.holds a && t.asserts.all (Cond.holds a)

/-! ## Coroutine types -/

/-- The frame starts with the resume and destroy pointers; the promise comes
next, and `coroutine_handle::promise` finds it there (the coroutine ABI gcc
and clang share). -/
def promiseAt : Nat := 16

structure Promise where
  name : String
  fields : List Field
  /-- the parameter of `return_value` -/
  takes : Ty
  deriving DecidableEq, Repr

/-! ## Headers -/

structure Record where
  name : String
  fields : List Field

/-- Names a header brings: a scope and what can be named through it. A guard is
the macro a client must define to see them. -/
structure Names where
  scope : String
  names : List String
  guard : Option String := none

structure File where
  name : String
  includes : List String := []
  offers : List Names := []

structure Header where
  functions : List (Fn × Option String) := []
  records : List Record := []
  /-- a function, a record it is handed by address, and the members it reads
  there; `none` when it depends on the whole record: it clears one, or walks an
  array -/
  handed : List (String × String × Option (List String)) := []
  templates : List Template := []
  promises : List Promise := []
  /-- awaitable types and what `co_await` of one gives -/
  awaits : List (String × Ty × Int) := []
  files : List File := []

variable (h : Header)

/-- The function a client that defines no feature macro sees. -/
def Header.fn (name : String) : Option Fn :=
  (h.functions.find? fun f => f.1.name = name && f.2.isNone).map (·.1)

def Header.layoutOf (r : String) : Option Layout :=
  ((h.records.find? fun x => x.name = r).map fun x => layout x.fields).or
    ((h.promises.find? fun p => p.name = r).map fun p =>
      let l := layout p.fields
      { l with offsets := l.offsets.map fun o => (o.1, o.2 + promiseAt) })

/-- What *fn* depends on in each record it is handed. -/
def Header.recordLayouts (fn : String) : List Layout :=
  (h.handed.filter fun e => e.1 = fn).filterMap fun (_, r, reads) =>
    (h.layoutOf r).map fun l => match reads with
      | none => l
      | some names => ⟨0, l.offsets.filter fun o => names.contains o.1⟩

def Header.contract (f : Fn) : Contract :=
  ⟨f.takes.reg, f.result.reg, f.ready, h.recordLayouts f.name⟩

def Header.exports : Library Symbol Contract :=
  (h.functions.filter fun f => f.1.exported).map fun f => (f.1.symbol, h.contract f.1)

/-- The files reached from the ones a client includes; `n` bounds the depth. -/
def reach (files : List File) : Nat → List String → List String
  | 0, from_ => from_
  | n + 1, from_ => from_ ++ reach files n
      ((files.filter fun f => from_.contains f.name).flatMap (·.includes))

def Header.offers (included : List String) (scope name : String) : Bool :=
  let seen := reach h.files h.files.length included
  h.files.any fun f => seen.contains f.name && f.offers.any fun o =>
    o.guard.isNone && o.scope == scope && o.names.contains name

/-! ## Uses -/

inductive Use where
  /-- a call; a constant argument is a literal -/
  | call (f : String) (x : Int) (constant : Bool)
  /-- `R (*p)(A) = f;` and a call through it -/
  | address (f : String) (x : Int)
  | instance (t : String) (a : Ty)
  | member (t : String) (a : Ty) (name : String)
  /-- an argument of type `a` for a parameter of the class -/
  | convert (t : String) (a : Ty)
  | coReturn (promise : String) (a : Ty)
  /-- `a v = co_await e;` -/
  | await (e : String) (a : Ty)
  /-- `#include` of files, and a name through them -/
  | name (files : List String) (scope name : String)
  deriving DecidableEq, Repr

def convertsTo (a b : Ty) : Bool :=
  a = b || (a.reg != .none && b.reg != .none && a != .text && b != .text)

def Fn.imports (h : Header) (f : Fn) : Option (Symbol × Contract) :=
  if f.exported then some (f.symbol, h.contract f) else none

def import? : Use → Option (Symbol × Contract)
  | .call f _ _ | .address f _ => (h.fn f).bind (Fn.imports h)
  | _ => none

/-- The value of a use, or `none` when it is ill-formed. -/
def compute : Use → Option Int
  | .call f x constant => do
    let f ← h.fn f
    guard (f.mode = .anytime || constant)
    pure (f.body.eval f.result x)
  | .address f x => do
    let f ← h.fn f
    guard (!f.callable && f.mode = .anytime)
    pure (f.body.eval f.result x)
  | .instance t a => do
    let t ← h.templates.find? fun c => c.name = t
    guard (t.accepts a)
    pure 0
  | .member t a m => do
    let t ← h.templates.find? fun c => c.name = t
    let m ← t.members.find? fun x => x.name = m
    guard (t.accepts a && m.needs.holds a)
    pure m.value
  | .convert t a => do
    let t ← h.templates.find? fun c => c.name = t
    guard (t.accepts a && !(t.explicitIf.any (Cond.holds a)))
    pure 0
  | .coReturn p a => do
    let p ← h.promises.find? fun x => x.name = p
    guard (convertsTo a p.takes)
    pure 0
  | .await e a => do
    let (_, t, v) ← h.awaits.find? fun x => x.1 = e
    guard (convertsTo t a)
    pure v
  | .name files scope n => do
    guard (files.all fun f => h.files.any fun x => x.name = f)
    guard (h.offers files scope n)
    pure 0

/-- A rebuilt use must also link. -/
def outcome (lib : Library Symbol Contract) (u : Use) : Option Int :=
  match import? h u with
  | none => compute h u
  | some need => if serves lib need then compute h u else none

structure LangEdit where
  cls : String
  edit : String
  old : Header
  new : Header
  uses : List Use

def imports (uses : List Use) : List (Symbol × Contract) := uses.filterMap (import? h)

def LangEdit.row (e : LangEdit) : Row where
  cls := e.cls
  edit := e.edit
  old := oldClient (imports e.old e.uses) e.new.exports
  rebuilt := rebuilt (e.uses.map (outcome e.old e.old.exports))
    (e.uses.map (outcome e.new e.new.exports))

/-- The old source compiles, links and runs against the old release. -/
def LangEdit.wellFormed (e : LangEdit) : Bool :=
  !e.uses.isEmpty && e.uses.all (fun u => (outcome e.old e.old.exports u).isSome) &&
  oldClient (imports e.old e.uses) e.old.exports = .keeps

/-! ## General rules -/

/-- A call of an immediate function with a run-time argument is ill-formed. -/
theorem immediate_needs_constants (f : Fn) (x : Int) (found : h.fn f.name = some f)
    (mode : f.mode = .immediate) : compute h (.call f.name x false) = none := by
  simp [compute, found, mode, guard]

/-- A constant call does not depend on the mode. -/
theorem constant_call_ignores_mode (h' : Header) (f : Fn) (m : Mode) (x : Int)
    (old : h.fn f.name = some f) (new : h'.fn f.name = some { f with mode := m }) :
    compute h (.call f.name x true) = compute h' (.call f.name x true) := by
  simp [compute, old, new, guard]

/-- An object with a call operator is no function: no pointer to it. -/
theorem object_has_no_function_pointer (f : Fn) (x : Int)
    (found : h.fn f.name = some f) (c : f.callable = true) :
    compute h (.address f.name x) = none := by
  simp [compute, found, c, guard]

/-- A tag is part of the symbol. -/
theorem tag_changes_symbol (f : Fn) (ts : List String) (nolabel : f.label = none)
    (ne : ts ≠ f.tags) : { f with tags := ts }.symbol ≠ f.symbol := by
  simp [Fn.symbol, nolabel, ne]

/-- So is the form of the object parameter. -/
theorem explicit_object_changes_symbol (f : Fn) (c : Bool) (nolabel : f.label = none)
    (was : f.object = some (.implicit c)) :
    { f with object := some .explicit }.symbol ≠ f.symbol := by
  simp [Fn.symbol, nolabel, was]

/-- A label replaces the whole symbol: nothing else of the declaration counts. -/
theorem label_hides_the_type (f : Fn) (s : String) (t : Ty) (l : f.label = some s) :
    { f with takes := t }.symbol = f.symbol := by
  simp [Fn.symbol, l]

/-- A member whose constraint fails is not there for that type. -/
theorem failed_constraint_rejects (t : Template) (a : Ty) (m : Member)
    (found : h.templates.find? (fun c => c.name = t.name) = some t)
    (which : t.members.find? (fun x => x.name = m.name) = some m)
    (no : m.needs.holds a = false) : compute h (.member t.name a m.name) = none := by
  simp [compute, found, which, no, guard]

/-- A failed static assertion rejects every use of the instance. -/
theorem failed_assertion_rejects (t : Template) (a : Ty) (c : Cond)
    (found : h.templates.find? (fun x => x.name = t.name) = some t)
    (mem : c ∈ t.asserts) (no : c.holds a = false) :
    compute h (.instance t.name a) = none := by
  simp [compute, found, Template.accepts, guard]
  exact fun _ => ⟨c, mem, no⟩

/-- The first empty member that shares its storage is at 0, and what follows is
placed as if it were not there. -/
theorem shared_empty_member_is_free (n : String) (at_ least : Nat) (fs : List Field) :
    (place at_ least [] ({ name := n, ty := .empty, shares := true } :: fs)).2 =
      (n, 0) :: (place at_ (Nat.max least 1) [0] fs).2 := by
  simp [place]

/-- What a client reached it still reaches when its files include more. -/
theorem included_files_are_reached (files : List File) (n : Nat) (from_ : List String)
    (f : String) (mem : f ∈ from_) : f ∈ reach files n from_ := by
  cases n with
  | zero => exact mem
  | succ n => exact List.mem_append.mpr (Or.inl mem)

/-- A header that is gone rejects its clients, wherever its names went. -/
theorem missing_file_rejects (files : List String) (scope n f : String) (mem : f ∈ files)
    (gone : h.files.any (fun x => x.name = f) = false) :
    compute h (.name files scope n) = none := by
  have : files.all (fun f => h.files.any fun x => decide (x.name = f)) = false := by
    rw [List.all_eq_false]; exact ⟨f, mem, by simp [gone]⟩
  simp [compute, this, guard]

end AbiLean.ApiBasis.Language
