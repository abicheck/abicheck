import AbiLean.ApiBasis.Core
import AbiLean.Layout

/-!
# What a client of a C header keeps in its binary

A type name is in no C binary. What a compiled client carries is where each
value it exchanges with the library lies: the register of an argument, of a
callback's argument and of a result; the offset and representation of a record
member; the size it strides an array by. These places are the *facts* the
client was built with, and the new library must still use the same ones.

A header names types and members; the *meaning* of a value (`role`) is what
stays the same when a name changes, so facts are keyed by role. Which member
carries which role is data of a release: it says what its library reads and
writes, not what the outcome is.

A rebuilt client is judged on the new header alone: every type, member and
conversion it names must still be there.
-/
namespace AbiLean.ApiBasis.CTypes

/-! ## Types -/

inductive CTy where
  | void | char | short | ushort | int | uint | long | float | double
  | record (tag : String)
  | alias (name : String)
  | ptr (to : CTy)
  | const (of : CTy)
  | array (of : CTy) (count : Nat)
  deriving DecidableEq, Repr

/-- A function type; `ms` is `__attribute__((ms_abi))`. -/
structure FnTy where
  params : List CTy
  ret : CTy := .int
  ellipsis : Bool := false
  ms : Bool := false
  noexcept : Bool := false
  deriving DecidableEq, Repr

/-- What a declarator can have: an object type, or a pointer to function. -/
inductive DTy where
  | data (t : CTy)
  | code (f : FnTy)
  deriving DecidableEq, Repr

instance : Coe CTy DTy := ⟨.data⟩
instance : Coe FnTy DTy := ⟨.code⟩

/-- Typedefs, targets already free of typedefs. -/
abbrev Aliases := List (String × DTy)

def Aliases.target (as : Aliases) (n : String) : Option DTy :=
  (as.find? fun a => a.1 = n).map (·.2)

/-- `t` without its typedef names; `none` when one of them is not declared. -/
def CTy.resolve (as : Aliases) : CTy → Option CTy
  | alias n => match as.target n with
    | some (.data t) => some t
    | _ => none
  | ptr t => (t.resolve as).map ptr
  | const t => (t.resolve as).map const
  | array t n => (t.resolve as).map (array · n)
  | t => some t

def DTy.resolve (as : Aliases) : DTy → Option DTy
  | .data (.alias n) => as.target n
  | .data t => (t.resolve as).map .data
  | .code f => some (.code f)

/-- Top-level `const` is not part of a parameter's type (6.7.6.3p15). -/
def CTy.value : CTy → CTy
  | const t => t
  | t => t

/-! ## Representation, on x86-64 SysV -/

/-- What the bytes of a value mean to whoever loads them. -/
inductive Kind where
  | none | gp (bytes : Nat) | sse (bytes : Nat)
  | array (of : Kind) (count : Nat)
  /-- An address, with what is behind it when both sides look there. -/
  | address (of : Kind)
  | record | anything
  deriving DecidableEq, Repr

def CTy.kind : CTy → Kind
  | void => .none
  | char => .gp 1
  | short | ushort => .gp 2
  | int | uint => .gp 4
  | long => .gp 8
  | float => .sse 4
  | double => .sse 8
  | record _ => .record
  | alias _ => .none
  | const t => t.kind
  | array t n => .array t.kind n
  | ptr t => .address (match t.kind with
      -- The members of a record are exchanged by role, see `Exchange`.
      | .record | .none => .anything
      | k => k)

def Kind.isSse : Kind → Bool
  | sse _ => true
  | _ => false

/-- `(size, alignment)` of an object type; a record's is `Rec.layout`. -/
def CTy.extent : CTy → Nat × Nat
  | char => (1, 1)
  | short | ushort => (2, 2)
  | int | uint | float => (4, 4)
  | long | double | ptr _ => (8, 8)
  | const t => t.extent
  | array t n => (t.extent.1 * n, t.extent.2)
  | void | record _ | alias _ => (0, 1)

/-! ## Calls -/

/-- Where one argument travels. The Microsoft convention numbers all
arguments together; SysV numbers integers and floats apart. -/
structure Place where
  ms : Bool
  sse : Bool
  index : Nat
  kind : Kind
  deriving DecidableEq, Repr

def placeFrom (ms : Bool) (gp sse : Nat) : List Kind → List Place
  | [] => []
  | k :: ks =>
    if ms then ⟨ms, k.isSse, gp, k⟩ :: placeFrom ms (gp + 1) sse ks
    else if k.isSse then ⟨ms, true, sse, k⟩ :: placeFrom ms gp (sse + 1) ks
    else ⟨ms, false, gp, k⟩ :: placeFrom ms (gp + 1) sse ks

/-- The default argument promotions (6.5.2.2p6): a float, and an integer type
narrower than `int`, unsigned ones included (6.3.1.1p2). -/
def CTy.promoted : CTy → CTy
  | float => double
  | char | short | ushort => int
  | const t => t.promoted
  | t => t

/-- What an argument is passed as: its parameter's type, or promoted when it
falls into the ellipsis. -/
def FnTy.passedAs (f : FnTy) (args : List CTy) : List CTy :=
  f.params ++ (args.drop f.params.length).map CTy.promoted

/-- The place of every argument of a call of `f`, by role, then the result. -/
def FnTy.places (f : FnTy) (args : List (String × CTy)) : List (String × Place) :=
  (args.map (·.1)).zip
      (placeFrom f.ms 0 0 ((f.passedAs (args.map (·.2))).map CTy.kind)) ++
    [("result", ⟨f.ms, f.ret.kind.isSse, 0, f.ret.kind⟩)]

/-! ## Records -/

structure Field where
  name : String
  type : DTy
  deriving DecidableEq, Repr

/-- A member is a field, or a nested union whose alternatives are structs.
Without a name it injects its fields' names (6.7.2.1p13). -/
inductive Member where
  | field (f : Field)
  | overlay (name : Option String) (alternatives : List (List Field))
  deriving DecidableEq, Repr

structure Rec where
  tag : String
  packed : Bool := false
  /-- `none`: declared, not defined. -/
  body : Option (List Member) := some []
  deriving DecidableEq, Repr

/-- `union tag { … }` lays its members out as one unnamed overlay does. -/
def Rec.union (tag : String) (members : List Field) (packed := false) : Rec :=
  { tag, packed, body := some [.overlay none (members.map ([·]))] }

open AbiLean.Layout (FType alignUp)

def Field.box (packed : Bool) (f : Field) : FType :=
  let (size, align) := match f.type with
    | .data t => t.extent
    | .code _ => (8, 8)
  ⟨f.name, size, if packed then 1 else align⟩

/-- A union's alignment is its strictest alternative's. -/
def overlayAlign (alts : List (List FType)) : Nat :=
  alts.foldl (fun m a => max m (Layout.maxAlign a)) 1

/-- The end of the longest alternative. -/
def overlayEnd (alts : List (List FType)) : Nat :=
  alts.foldl (fun m a => max m (Layout.endFrom 0 a)) 0

def overlayBox (alts : List (List FType)) : FType :=
  ⟨"", alignUp (overlayEnd alts) (overlayAlign alts), overlayAlign alts⟩

def Member.box (packed : Bool) : Member → FType
  | field f => f.box packed
  | overlay _ alts => overlayBox (alts.map (·.map (Field.box packed)))

/-- `(size, alignment)`, from the sequential layout of `AbiLean.Layout`. -/
def layout (packed : Bool) (ms : List Member) : Nat × Nat :=
  let boxes := ms.map (Member.box packed)
  (Layout.sizeOf boxes, Layout.maxAlign boxes)

/-- How a member is reached, and where it is. -/
structure Slot where
  path : List String
  offset : Nat
  type : DTy
  deriving DecidableEq, Repr

def run (packed : Bool) (start : Nat) (scope : List String) (fs : List Field) : List Slot :=
  (fs.zip (Layout.offsetsFrom 0 (fs.map (Field.box packed)))).map fun (f, o) =>
    ⟨scope ++ [f.name], start + o, f.type⟩

def Member.slots (packed : Bool) (start : Nat) : Member → List Slot
  | field f => [⟨[f.name], start, f.type⟩]
  | overlay name alts => (alts.map (run packed start name.toList)).flatten

def slots (packed : Bool) (ms : List Member) : List Slot :=
  ((ms.zip (Layout.offsets (ms.map (Member.box packed)))).map
    fun (m, o) => m.slots packed o).flatten

def Rec.slots (r : Rec) : List Slot := (r.body.map (CTypes.slots r.packed)).getD []

def Rec.slot (r : Rec) (path : List String) : Option Slot :=
  r.slots.find? fun s => s.path = path

/-! ## Releases -/

structure Fn where
  name : String
  /-- The meaning and type of each parameter. -/
  params : List (String × DTy)
  ret : DTy := .data .int
  /-- `extern "C"`, as every function of a C header. -/
  clinkage : Bool := true
  deriving DecidableEq, Repr

/-- The library calls the function pointer parameter `api` was given with
these arguments. -/
structure Callback where
  api : String
  args : List (String × CTy)

/-- The member through which the two sides exchange the value `role`. -/
structure Exchange where
  role : String
  tag : String
  path : List String
  /-- Arguments, when the member is a function pointer that is called. -/
  args : List (String × CTy) := []

structure Release where
  /-- The client is C++: `void *` converts to no other pointer. -/
  cxx : Bool := false
  aliases : Aliases := []
  records : List Rec := []
  fns : List Fn := []
  /-- Definitions the header does not show. -/
  hidden : List Rec := []
  callbacks : List Callback := []
  exchanges : List Exchange := []

def findRec (rs : List Rec) (tag : String) : Option Rec :=
  rs.find? fun r => r.tag = tag && r.body.isSome

/-- The definition the library itself is compiled with. -/
def Release.definition (r : Release) (tag : String) : Option Rec :=
  findRec (r.hidden ++ r.records) tag

inductive Fact where
  | symbol
  | place (p : Place)
  /-- The client creates objects of the record, singly or in an array. -/
  | object (size align : Nat)
  | member (offset : Nat) (kind : Kind)
  | entry (offset : Nat) (places : List (String × Place))
  deriving DecidableEq, Repr

inductive Key where
  /-- C++ mangles the resolved parameter types, C none. -/
  | sym (name : String) (params : Option (List DTy))
  | arg (fn role : String)
  | callback (api role : String)
  | object (tag : String)
  | role (name : String)
  deriving DecidableEq, Repr

def Release.fnType (r : Release) (f : Fn) : Option (List DTy × DTy) := do
  let ps ← f.params.mapM (·.2.resolve r.aliases)
  let t ← f.ret.resolve r.aliases
  return (ps, t)

def DTy.passes : DTy → CTy
  | .data t => t
  -- A function's address, compared by what the callback facts say.
  | .code _ => .ptr .void

def Release.fnFacts (r : Release) (f : Fn) : List (Key × Fact) :=
  match r.fnType f with
  | none => []
  | some (ps, t) =>
    let call : FnTy := { params := ps.map DTy.passes, ret := t.passes }
    let sym := if f.clinkage then none
      else some (ps.map fun | .data p => .data p.value | c => c)
    (.sym f.name sym, .symbol) ::
      (call.places (f.params.map fun p => (p.1, .void))).map fun (role, p) =>
        (.arg f.name role, .place p)

/-- The function type of the callback a function takes. -/
def Release.callbackType (r : Release) (api : String) : Option FnTy := do
  let f ← r.fns.find? fun f => f.name = api
  let (ps, _) ← r.fnType f
  ps.findSome? fun | .code g => some g | _ => none

def Release.callbackFacts (r : Release) (c : Callback) : List (Key × Fact) :=
  match r.callbackType c.api with
  | none => []
  | some g => (g.places c.args).map fun (role, p) => (.callback c.api role, .place p)

def Release.exchangeFact (r : Release) (e : Exchange) : Option (Key × Fact) := do
  let d ← r.definition e.tag
  let s ← d.slot e.path
  let t ← s.type.resolve r.aliases
  return (.role e.role, match t with
    | .data t => .member s.offset t.kind
    | .code g => .entry s.offset (g.places e.args))

def Release.objectFact (r : Release) (tag : String) : Option (Key × Fact) := do
  let d ← r.definition tag
  let ms ← d.body
  let (size, align) := layout d.packed ms
  return (.object tag, .object size align)

/-- Everything the library of a release relies on. -/
def Release.library (r : Release) : Library Key Fact :=
  (r.fns.map r.fnFacts).flatten ++ (r.callbacks.map r.callbackFacts).flatten ++
    r.exchanges.filterMap r.exchangeFact ++
    ((r.hidden ++ r.records).map (·.tag)).filterMap r.objectFact

/-! ## Clients -/

inductive Use where
  /-- `to v = fn(args)`; the arguments' types are named as the client names them. -/
  | call (fn : String) (args : List DTy) (to : DTy := .data .int)
  /-- `to v = <from>`: names a type and converts to it. -/
  | init (to «from» : DTy)
  /-- Defines objects of the record. -/
  | object (tag : String)
  /-- Declares a pointer to the tag. -/
  | names (tag : String)
  /-- `x.path = <from>`. -/
  | store (tag : String) (path : List String) («from» : DTy)
  /-- `to v = x.path`. -/
  | load (tag : String) (path : List String) (to : DTy)
  /-- `x.path(args)`. -/
  | through (tag : String) (path : List String) (args : List CTy)
  /-- `= {v}`: initializes the first named member (6.7.9p17). -/
  | brace (tag : String) («from» : CTy)
  deriving DecidableEq, Repr

def CTy.arithmetic : CTy → Bool
  | char | short | ushort | int | uint | long | float | double => true
  | _ => false

def CTy.isConst : CTy → Bool
  | const _ => true
  | _ => false

/-- Implicit conversion, for the types clients pass. A pointer converts to one
to the same type or to `void *`, in C also from `void *`, and never drops the
const of what it points to (6.3.2.3p2, 6.5.16.1p1, [conv.ptr]); a function
pointer only drops `noexcept` ([conv.fctptr]; C has none to drop). C++ alone
adds const below the first pointer; no client here does. -/
def converts (cxx : Bool) : DTy → DTy → Bool
  | .data a, .data b =>
    a.value = b.value || (a.value.arithmetic && b.value.arithmetic) ||
      match a.value, b.value with
      | .array a _, .ptr b => pointee a b
      | .ptr a, .ptr b => pointee a b
      | _, _ => false
  | .code f, .code g => f = g || f = { g with noexcept := true }
  | _, _ => false
where
  pointee (a b : CTy) : Bool :=
    (b.isConst || !a.isConst) &&
      (a.value = b.value || b.value = .void || (a.value = .void && !cxx))

/-- What the compiled use does: a member it sets says which kind it wrote. -/
inductive Effect where
  | ok | wrote (kind : Kind)
  deriving DecidableEq, Repr

/-- A use that is well-formed when `b` holds. -/
def when (b : Bool) (e : Effect := .ok) : Option Effect := if b then some e else none

def Release.slot (r : Release) (tag : String) (path : List String) : Option DTy := do
  let d ← findRec r.records tag
  let s ← d.slot path
  s.type.resolve r.aliases

def Release.evaluate (r : Release) : Use → Option Effect
  | .call fn args to => do
    let f ← r.fns.find? fun f => f.name = fn
    let (ps, t) ← r.fnType f
    let given ← args.mapM (·.resolve r.aliases)
    let to ← to.resolve r.aliases
    when (given.length = ps.length && (given.zip ps).all (fun (a, p) => converts r.cxx a p)
      && converts r.cxx t to)
  | .init to src => do
    let to ← to.resolve r.aliases
    let src ← src.resolve r.aliases
    when (converts r.cxx src to)
  | .object tag => when (findRec r.records tag).isSome
  | .names tag => when (r.records.any fun d => d.tag = tag)
  | .store tag path src => do
    let to ← r.slot tag path
    let src ← src.resolve r.aliases
    when (converts r.cxx src to)
  | .load tag path to => do
    let src ← r.slot tag path
    let to ← to.resolve r.aliases
    when (converts r.cxx src to)
  | .through tag path args => do
    match ← r.slot tag path with
    | .code g => when (args.length = g.params.length &&
        (args.zip g.params).all fun (a, p) => converts r.cxx (.data a) (.data p))
    | _ => none
  | .brace tag src => do
    let d ← findRec r.records tag
    let s ← d.slots.head?
    match ← s.type.resolve r.aliases with
    | .data t => when (converts r.cxx (.data src) (.data t)) (.wrote t.kind)
    | _ => none

/-- What the client's binary holds of the release it was built against: the
functions it calls and the callbacks it hands to them, every member its
library exchanges, and the size of the records it defines for the library. -/
def Release.baked (r : Release) (uses : List Use) : List (Key × Fact) :=
  let called := uses.filterMap fun | .call fn _ _ => some fn | _ => none
  let shared := r.exchanges.map (·.tag)
  let created := (uses.filterMap fun | .object tag => some tag | _ => none).filter
    shared.contains
  ((r.fns.filter fun f => called.contains f.name).map r.fnFacts).flatten ++
    ((r.callbacks.filter fun c => called.contains c.api).map r.callbackFacts).flatten ++
    r.exchanges.filterMap r.exchangeFact ++ created.filterMap r.objectFact

structure Edit where
  cls : String
  edit : String
  old : Release
  new : Release
  uses : List Use

def Edit.row (e : Edit) : Row :=
  { cls := e.cls, edit := e.edit
    old := oldClient (e.old.baked e.uses) e.new.library
    rebuilt := rebuilt (e.uses.map e.old.evaluate) (e.uses.map e.new.evaluate) }

/-- The client compiles against the old release, runs with it and uses it. -/
def Edit.wellFormed (e : Edit) : Bool :=
  !e.uses.isEmpty && e.uses.all (fun u => (e.old.evaluate u).isSome) &&
    decide (oldClient (e.old.baked e.uses) e.old.library = .keeps)

end AbiLean.ApiBasis.CTypes
