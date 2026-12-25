import AbiLean.ApiBasis.Function
import AbiLean.ApiBasis.Layout.Interface
import AbiLean.Layout

/-!
# Classes: base subobjects, virtual tables, and calls through them

The Itanium C++ ABI, as far as the edits of `inheritance` and `class_virtual`
reach it:

* 1.1, "POD for the purpose of layout": a class lends its tail padding to a
  derived class unless it is a POD of C++03: no base, no virtual function, no
  constructor, destructor or copy assignment the user provided, no non-public
  member, no reference, no default member initializer. `= default` provides nothing, and a move assignment does not count.
* 2.4 II: the primary base (the first non-virtual dynamic base) is at offset 0,
  or the class adds a vptr; the other non-virtual bases and then the members
  follow in declaration order; an empty base is at offset 0 and takes no
  space. A base occupies its `nvsize`.
* 2.4 III: virtual bases follow the non-virtual part in inheritance graph
  order, an empty one at offset 0; their offsets are read from the vtable.
* 2.5.2: the primary vtable holds the primary base's slots, each naming its
  final overrider, then a slot for each virtual function the class declares
  that overrides none of them, or whose covariant result needs an adjustment;
  a virtual destructor has two slots. Every other dynamic base subobject, at
  any depth, keeps a table of its own.
* 5.2.3: the vtable is defined where the key function is (the first virtual
  function that is neither pure nor inline). Without one every binary that
  constructs an object defines its own copy.

A client's object is constructed and destroyed by the library's functions
where the class declares them out of line, and by the client's own code where
they are implicit or inline; that code in turn needs the bases' functions and
the vtable.

A program is a list of classes, bases before the classes that derive from
them, so one left fold lays every class out. `Program.admitted` turns down
what is not modelled: a nearly empty virtual base as the primary base, one
class as two bases of an object, and a private virtual base (gcc derives from
such a class, clang does not). A member of class type and bit-fields
(`Record`) have no notation here.

Where compilers or optimization levels differ, the library exports nothing:
the complete-object destructor of a class whose virtual destructor is inline
(gcc exports it, clang does not), an inline constructor the library happens to
call, and the vtable that only such a constructor needs.
-/
namespace AbiLean.ApiBasis.Class
open AbiLean.Layout (FType alignUp)

/-- A member function by what its symbol names beside the class. -/
structure Id where
  name : String
  params : List Ty := []
  const : Bool := false
  /-- For a slot of its own: the class an adjusted covariant result points to. -/
  result : Option String := none
  deriving DecidableEq, Repr

/-- The function a slot runs, whichever result its caller expects. -/
def Id.function (i : Id) : Id := { i with result := none }

structure Method where
  id : Id
  isVirtual : Bool := false
  pure : Bool := false
  inline : Bool := false
  /-- `= default` where it is declared: inline, and not provided by the user. -/
  defaulted : Bool := false
  isFinal : Bool := false
  isNoexcept : Bool := false
  /-- Declared `override`: ill-formed when it overrides nothing. -/
  saysOverride : Bool := false
  /-- The class a pointer result points to, for covariant overriders. -/
  returns : Option String := none
  access : Access := .pub
  /-- What a call answers. -/
  value : Nat := 0
  deriving DecidableEq, Repr

structure Base where
  name : String
  isVirtual : Bool := false
  access : Access := .pub
  deriving DecidableEq, Repr

structure Decl where
  name : String
  bases : List Base := []
  fields : List FType := []
  /-- The fields that are private or protected. -/
  nonPublic : List String := []
  /-- The fields of reference type, and the ones with an initializer. -/
  references : List String := []
  initialized : List String := []
  /-- Constructors, destructor and copy assignment (`ctorName`, `dtorName`,
  `assignName`) are here when the class declares them. -/
  methods : List Method := []
  isFinal : Bool := false
  /-- `visibility("hidden")`: the class exports nothing. -/
  hidden : Bool := false
  /-- The library itself constructs objects of the class. -/
  constructed : Bool := false
  deriving DecidableEq, Repr

abbrev Program := List Decl

def ctorName : String := "+"
def dtorName : String := "~"
def assignName : String := "="

/-- The destructor's two slots: the complete-object and the deleting one. -/
def dtorIds : List Id := [⟨dtorName, [.named "complete"], false, none⟩,
  ⟨dtorName, [.named "deleting"], false, none⟩]

def Method.ids (m : Method) : List Id := if m.id.name = dtorName then dtorIds else [m.id]

/-- *m* is the function the slot runs, or overrides it. -/
def Method.matches (m : Method) (s : Id) : Bool := m.ids.contains s.function

def Decl.declares (d : Decl) (name : String) : Option Method :=
  d.methods.find? fun m => m.id.name = name

def Method.userProvided (m : Method) : Bool :=
  !m.defaulted && [ctorName, dtorName, assignName].contains m.id.name

/-- Defined in the library alone: a client that needs it imports it. -/
def Method.outOfLine (m : Method) : Bool := !m.inline && !m.defaulted

/-- A pure function has no definition, but for a destructor, which the
derived classes' destructors call ([class.dtor]). -/
def Method.defined (m : Method) : Bool := !m.pure || m.id.name = dtorName

structure Slot where
  id : Id
  /-- The class whose function the slot names. -/
  owner : String
  pure : Bool := false
  isFinal : Bool := false
  isNoexcept : Bool := false
  /-- The slot's own result type; an overrider's may differ from it. -/
  returns : Option String := none
  deriving DecidableEq, Repr

/-- The table of a dynamic base subobject. -/
structure SubTable where
  base : String
  /-- Its offset, for a non-virtual base. -/
  at' : Nat
  slots : List Slot
  deriving DecidableEq, Repr

/-- What the ABI computes for one class. -/
structure Info where
  decl : Decl
  dynamic : Bool
  empty : Bool
  nvsize : Nat
  nvalign : Nat
  size : Nat
  align : Nat
  /-- Offsets of the non-virtual base subobjects, the inherited ones included. -/
  bases : List (String × Nat)
  /-- Offsets of the non-static members, the inherited ones included. -/
  fields : List (String × Nat)
  /-- Every virtual base, in inheritance graph order, with its offset. -/
  vbases : List (String × Nat)
  /-- The virtual bases in the order the vtable holds their offsets. -/
  vtableBases : List String
  /-- The bases inside a virtual base: that one, and the offset in it. -/
  vinner : List (String × String × Nat)
  /-- The members of the virtual bases: which one, and the offset in it. -/
  vfields : List (String × String × Nat)
  slots : List Slot
  /-- The tables of every other non-virtual dynamic base subobject. -/
  secondary : List SubTable
  /-- The tables in the virtual bases, offsets within the virtual base. -/
  virtuals : List SubTable
  deriving DecidableEq, Repr

abbrev Table := List Info

def Table.find (t : Table) (c : String) : Option Info := List.find? (fun i => i.decl.name = c) t

def shift (by' : Nat) (xs : List (String × Nat)) : List (String × Nat) :=
  xs.map fun x => (x.1, x.2 + by')

def Info.part (i : Info) : FType := ⟨i.decl.name, i.nvsize, i.nvalign⟩

def Info.allSlots (i : Info) : List Slot :=
  i.slots ++ (i.secondary ++ i.virtuals).flatMap (·.slots)

/-! ## Virtual tables -/

/-- The overrider *m* of class *c* takes over the slot it matches. -/
def override (c : String) (ms : List Method) (s : Slot) : Slot :=
  match ms.find? fun m => m.matches s.id with
  | some m =>
    { s with owner := c, pure := m.pure, isFinal := m.isFinal, isNoexcept := m.isNoexcept }
  | none => s

def SubTable.placed (c : String) (ms : List Method) (by' : Nat) (s : SubTable) : SubTable :=
  { s with at' := s.at' + by', slots := s.slots.map (override c ms) }

/-- A covariant result that lives at another address than the overridden one
is returned adjusted, so callers of the overrider need a slot of their own. -/
def adjusted (offsetIn : String → String → Option Nat) (m : Method) (s : Slot) : Bool :=
  match m.returns, s.returns with
  | some d, some b => d ≠ b && offsetIn d b ≠ some 0
  | _, _ => false

def newSlots (offsetIn : String → String → Option Nat) (c : String) (inherited : List Slot)
    (all : List Slot) (ms : List Method) : List Slot :=
  ms.flatMap fun m =>
    let overrides := all.any fun s => m.matches s.id
    if !(m.isVirtual || overrides) then []
    else m.ids.filterMap fun i =>
      let new : Slot := { id := i, owner := c, pure := m.pure, isFinal := m.isFinal,
                          isNoexcept := m.isNoexcept, returns := m.returns }
      match inherited.find? fun s => s.id.function = i with
      | some s =>
        if adjusted offsetIn m s then some { new with id := { i with result := m.returns } }
        else none
      | none => some new

/-- A virtual base has one table however many bases share it: each slot names
the overrider some path to it has, if one has. -/
def shared (own : SubTable) (paths : List SubTable) : SubTable :=
  { own with slots := own.slots.map fun s =>
      ((paths.flatMap (·.slots)).find? fun x =>
        x.id = s.id && x.owner ≠ s.owner && paths.any (·.base = own.base)).getD s }

/-! ## One class -/

/-- A class that declares no destructor has one, and it overrides the virtual
destructors of the bases ([class.dtor]). It is declared last (2.5.2). -/
def Decl.implicitDtor (d : Decl) (inherited : List Slot) : List Method :=
  if (d.declares dtorName).isNone && inherited.any fun s => s.id.name = dtorName then
    [{ id := { name := dtorName }, isVirtual := true, inline := true, defaulted := true }]
  else []

/-- Where the parts of a class start: 0, or after the vptr or primary base. -/
def Table.head (primary : Option Info) (dynamic : Bool) : Nat × Nat :=
  match primary with
  | some p => (p.nvsize, p.nvalign)
  | none => if dynamic then (8, 8) else (0, 1)

/-- As large to a derived class as on its own. -/
def Decl.pod (d : Decl) (dynamic : Bool) : Bool :=
  d.bases.isEmpty && !dynamic && !d.methods.any (·.userProvided) &&
    (d.nonPublic ++ d.references ++ d.initialized).isEmpty

def describe (t : Table) (d : Decl) : Info :=
  let direct := d.bases.filterMap fun b => (t.find b.name).map (b, ·)
  let nv := (direct.filter fun x => !x.1.isVirtual).map (·.2)
  let inheritedSlots := direct.flatMap (·.2.allSlots)
  let methods := d.methods ++ d.implicitDtor inheritedSlots
  -- Virtual bases in inheritance graph order, each once.
  let vnames := (direct.flatMap fun x =>
    (if x.1.isVirtual then [x.1.name] else []) ++ x.2.vbases.map (·.1)).eraseDups
  let dynamic := d.methods.any (·.isVirtual) || direct.any (·.2.dynamic) || !vnames.isEmpty
  let primary := nv.find? (·.dynamic)
  let rest := (nv.filter fun i => primary.map (·.decl.name) ≠ some i.decl.name)
  let solid := rest.filter fun i => !i.empty
  let hollow := rest.filter (·.empty)
  let (start, align0) := Table.head primary dynamic
  let parts := solid.map Info.part ++ d.fields
  let offsets := AbiLean.Layout.offsetsFrom start parts
  let nvend := AbiLean.Layout.endFrom start parts
  let nvalign := parts.foldl (fun a p => max a p.align) align0
  let basesAt := (primary.toList.map fun p => (p, 0)) ++ hollow.map (·, 0) ++ solid.zip offsets
  let own := (d.fields.map (·.name)).zip (offsets.drop solid.length)
  -- The virtual bases follow the non-virtual part.
  let virt := vnames.filterMap t.find
  let vparts := (virt.filter fun i => !i.empty).map Info.part
  let voffsets := AbiLean.Layout.offsetsFrom nvend vparts
  let align := vparts.foldl (fun a p => max a p.align) nvalign
  let size := alignUp (max 1 (AbiLean.Layout.endFrom nvend vparts)) align
  let bases := basesAt.flatMap fun (i, at') => (i.decl.name, at') :: shift at' i.bases
  let offsetIn (derived base : String) : Option Nat :=
    if derived = base then some 0
    else if derived = d.name then (bases.find? fun x => x.1 = base).map (·.2)
    else (t.find derived).bind fun i => (i.bases.find? fun x => x.1 = base).map (·.2)
  let inherited := (primary.map (·.slots)).getD []
  { decl := d, dynamic
    empty := !dynamic && d.fields.isEmpty && nv.all (·.empty)
    nvsize := if d.pod dynamic && !d.fields.isEmpty then size else nvend
    nvalign, size, align, bases
    fields := (basesAt.flatMap fun (i, at') => shift at' i.fields) ++ own
    vbases := virt.map fun i => (i.decl.name,
      ((vparts.map (·.name)).zip voffsets).lookup i.decl.name |>.getD 0)
    vtableBases := ((primary.map (·.vtableBases)).getD [] ++ vnames).eraseDups
    vinner := virt.flatMap fun i => i.bases.map fun (b, at') => (b, i.decl.name, at')
    vfields := virt.flatMap fun i => i.fields.map fun (f, at') => (f, i.decl.name, at')
    slots := inherited.map (override d.name methods) ++
      newSlots offsetIn d.name inherited inheritedSlots methods
    secondary := basesAt.flatMap fun (i, at') =>
      let tables := if primary.map (·.decl.name) = some i.decl.name then i.secondary
        else (if i.dynamic then [⟨i.decl.name, 0, i.slots⟩] else []) ++ i.secondary
      tables.map (SubTable.placed d.name methods at')
    virtuals := (virt.flatMap fun i =>
      (if i.dynamic then [⟨i.decl.name, 0, i.slots⟩] else []) ++ i.secondary).map fun s =>
        SubTable.placed d.name methods 0
          (shared s ((direct.flatMap (·.2.virtuals)).filter fun x => x.base = s.base)) }

def tables (p : Program) : Table := p.foldl (fun t d => t ++ [describe t d]) []

/-- Every `override` overrides something. -/
def Program.valid (p : Program) : Bool :=
  p.all fun d => d.methods.all fun m => !m.saysOverride ||
    d.bases.any fun b => ((tables p).find b.name).any fun i => i.allSlots.any fun s => m.matches s.id

/-- Two paths to a shared virtual base override a function of it, and nothing
overrides both ([class.virtual]/2). -/
def Info.ambiguousOverrider (t : Table) (i : Info) : Bool :=
  let paths := (i.decl.bases.filterMap fun b => t.find b.name).flatMap fun j =>
    j.virtuals ++ if i.decl.bases.any (fun b => b.isVirtual && b.name = j.decl.name) then
      [⟨j.decl.name, 0, j.slots⟩] else []
  i.virtuals.any fun s => s.slots.any fun x => x.owner ≠ i.decl.name &&
    (paths.filter fun q => q.base = s.base).any fun q => q.slots.any fun y =>
      y.id = x.id && y.owner ≠ x.owner &&
        -- An overrider in a base of the other's class is overridden itself.
        !((t.find x.owner).any fun j =>
          (j.bases.map (·.1) ++ j.vbases.map (·.1) ++ j.vinner.map (·.1)).contains y.owner)

/-- The program is one this file lays out as compilers do. -/
def Program.admitted (p : Program) : Bool :=
  let t := tables p
  t.all fun i =>
    let direct := i.decl.bases.filterMap fun b => (t.find b.name).map (b, ·)
    let all := i.bases.map (·.1) ++ i.vbases.map (·.1) ++ i.vinner.map (·.1)
    all.length = all.eraseDups.length && !i.ambiguousOverrider t &&
      (direct.any (fun x => !x.1.isVirtual && x.2.dynamic) ||
        !(i.vbases.filterMap fun b => t.find b.1).any fun v =>
          v.dynamic && v.nvsize = 8 && v.fields.isEmpty) &&
      direct.all fun (b, j) => b.access = .pub || !(b.isVirtual || !j.vbases.isEmpty)

/-! ## What a client does with a class -/

inductive Use where
  /-- Constructs and destroys an object: `C c;`. -/
  | make (cls : String)
  /-- Reads a member, inherited or own. -/
  | field (cls member : String)
  /-- Converts `C *` to `B *`. -/
  | upcast (cls base : String)
  /-- Calls with arguments of the types *id* names, through a pointer or
  reference to a *cls*: the slot, for a virtual function. -/
  | callVia (cls : String) (id : Id)
  /-- Calls on a complete object: the final overrider, directly. -/
  | callOn (cls : String) (id : Id)
  /-- Derives a class, defines *overrides* with `override`, constructs it and
  hands it to the library. -/
  | derive (cls : String) (overrides : List Id)
  /-- Catches a *cls* the library throws by its base. -/
  | catchAs (cls base : String)
  /-- Declares a pointer to the class. -/
  | name (cls : String)
  deriving DecidableEq, Repr

inductive Key where
  | extent (cls : String)
  | member (cls field : String)
  | base (cls base : String)
  | slot (cls : String) (index : Nat)
  | table (cls : String)
  /-- The vtable and the type_info defined with it. -/
  | vtable (cls : String)
  | function (cls : String) (id : Id)
  | handler (cls base : String)
  deriving DecidableEq, Repr

inductive Answer where
  | extent (size align : Nat)
  | at (offset : Nat)
  /-- The offset is read at run time, from this entry of the vtable. -/
  | viaTable (entry : Nat)
  | runs (id : Id)
  /-- Each table of the class: the subobject, its offset, its slots; and the
  virtual bases whose offsets the first one holds. -/
  | tables (primary : List Id) (secondary virtuals : List (String × Nat × List Id))
      (bases : List String)
  | exported
  | matches (caught : Bool)
  deriving DecidableEq, Repr

def SubTable.shape (s : SubTable) : String × Nat × List Id := (s.base, s.at', s.slots.map (·.id))

/-- What a derived class copies of the class it derives from. -/
def Info.shape (i : Info) : Answer :=
  .tables (i.slots.map (·.id)) (i.secondary.map (·.shape)) (i.virtuals.map (·.shape)) i.vtableBases

/-- A class whose declarations of a name a lookup finds, and the virtual base
it was found in, which every path to that base shares. -/
abbrev Found := Decl × Option String

/-- The subobject of *x* is one of the subobject of *y*: they share a virtual
base, and what *y* declares hides what *x* does. -/
def hides (t : Table) (y x : Found) : Bool :=
  x.2.any fun v => y ≠ x && (t.find y.1.name).any fun i => (i.vbases.map (·.1)).contains v

def found (t : Table) : Nat → String → String → List Found
  | 0, _, _ => []
  | fuel + 1, c, name => ((t.find c).map fun i =>
    if (i.decl.declares name).isSome then [(i.decl, none)]
    else
      let all := (i.decl.bases.flatMap fun b => (found t fuel b.name name).map fun x =>
        (x.1, x.2.or (if b.isVirtual then some b.name else none))).eraseDups
      all.filter fun x => !all.any fun y => hides t y x).getD []

/-- [class.member.lookup]: the class whose declarations of the name a call on
*c* sees, or `none` when two bases have one each. -/
def declaring (t : Table) (fuel : Nat) (c name : String) : Option Decl :=
  match found t fuel c name with
  | [x] => some x.1
  | _ => none

def Method.fn (m : Method) : Fn :=
  { name := m.id.name, params := m.id.params, member := true, constQual := m.id.const }

/-- The function a call names: the best match among those declarations. -/
def resolve (p : Program) (c : String) (id : Id) : Option (Decl × Method) :=
  (declaring (tables p) p.length c id.name).bind fun d =>
    (unique (fun x y => wins x.1 y.1) ((d.methods.filter fun m => m.id.name = id.name).filterMap
      fun m => (viable (some { isConst := id.const }) (id.params.map fun t => { ty := t }) m.fn).map
        fun r => (r, m))).map fun x => (d, x.2)

/-- The key function: the first virtual function neither pure nor inline. -/
def keyFunction (i : Info) : Option Method :=
  i.decl.methods.find? fun m =>
    m.outOfLine && !m.pure && i.slots.any fun s => m.matches s.id

/-- The library's code refers to the vtable, so it defines the vtable: a key
function, or a constructor or destructor of its own. -/
def Info.emitted (i : Info) : Bool :=
  i.dynamic && ((keyFunction i).isSome || i.decl.constructed ||
    i.decl.methods.any fun m => m.outOfLine && [ctorName, dtorName].contains m.id.name)

/-- The library exports the function: out of line, or inline and named by a
vtable the library defines. -/
def definedFunction (p : Program) (c : String) (id : Id) : Bool :=
  ((tables p).find c).any fun i => !i.decl.hidden &&
    (i.decl.methods.find? fun m => m.matches id).any fun m => m.defined &&
      (m.outOfLine || (m.id.name ≠ dtorName && (tables p).any fun j =>
        j.emitted && j.allSlots.any fun s => s.owner = c && s.id.function = id.function))

def slotIndex : List Slot → Id → Option Nat
  | [], _ => none
  | s :: ss, id => if s.id = id then some 0 else (slotIndex ss id).map (· + 1)

def position (xs : List String) (x : String) : Option Nat :=
  (xs.zip (List.range xs.length)).lookup x

def baseAnswer (i : Info) (b : String) : Option Answer :=
  match position i.vtableBases b with
  | some k => some (.viaTable k)
  | none => (i.bases.lookup b).map .at

/-- How code reaches the base *b* in an *i*; one inside a virtual base is at a
fixed offset from that base. -/
def toBase (i : Info) (b : String) : List (Key × Answer) :=
  match baseAnswer i b, i.vinner.lookup b with
  | some a, _ => [(.base i.decl.name b, a)]
  | none, some (v, at') =>
    ((baseAnswer i v).map (Key.base i.decl.name v, ·)).toList ++ [(.base v b, .at at')]
  | none, none => []

/-- How code reaches the member *f* in an *i*. -/
def toField (i : Info) (f : String) : List (Key × Answer) :=
  match i.fields.lookup f, i.vfields.lookup f with
  | some at', _ => [(.member i.decl.name f, .at at')]
  | none, some (v, at') => toBase i v ++ [(.member v f, .at at')]
  | none, none => []

def imported (c : String) (id : Id) : Key × Answer := (.function c id.function, .exported)

/-- The slot a call of *m* through class *i* reads: the one with the
overrider's own result, where there is one. -/
def callSlot (i : Info) (m : Method) : Option (List (Key × Answer)) :=
  let ids := [{ m.id with result := m.returns }, m.id]
  match ids.findSome? fun id => (slotIndex i.slots id).map (id, ·) with
  | some (id, k) => some [(.slot i.decl.name k, .runs id)]
  | none =>
    ((i.secondary ++ i.virtuals).find? fun s => s.slots.any fun x => x.id = m.id).map fun s =>
      toBase i s.base ++
        ((slotIndex s.slots m.id).map fun k => (Key.slot s.base k, Answer.runs m.id)).toList

/-- The class's vtable, where the library alone defines it. -/
def tableImport (i : Info) : List (Key × Answer) :=
  if (keyFunction i).isSome then [(.vtable i.decl.name, .exported)] else []

/-- The type_info of a class, or of its bases where the client emits it. -/
def typeInfo (p : Program) : Nat → String → List (Key × Answer)
  | 0, _ => []
  | fuel + 1, c => (((tables p).find c).map fun i =>
    if (keyFunction i).isSome then tableImport i
    else i.decl.bases.flatMap fun b => typeInfo p fuel b.name).getD []

/-- What constructing or destroying a *c*, a complete object or a base of one,
runs: *fn*, the library's, or code of the client that does the same with the
bases. The complete object also takes care of every virtual base, and hands a
base with virtual bases the table to use; any other sets its vptr. *cleanup* is
what else it needs for its bases, in the order it constructs them. -/
def lifetime (p : Program) (fn : Info → List (Key × Answer)) (vptr : Info → List (Key × Answer))
    (cleanup : List String → List (Key × Answer) := fun _ => []) :
    Nat → (complete : Bool) → String → List (Key × Answer)
  | 0, _, _ => []
  | fuel + 1, complete, c => (((tables p).find c).map fun i =>
    if !(fn i).isEmpty then fn i
    else
      let own := (i.decl.bases.filter (!·.isVirtual)).map (·.name)
      let parts := if complete then i.vbases.map (·.1) ++ own else own
      parts.flatMap (lifetime p fn vptr cleanup fuel false) ++ cleanup parts ++
        if complete || i.vbases.isEmpty then vptr i else []).getD []

def outOfLine (name : String) (i : Info) : List (Key × Answer) :=
  match i.decl.declares name with
  | some m => if m.outOfLine then (m.ids.take 1).map (imported i.decl.name) else []
  | none => []

/-- The functions a table built in the client names, and what an inline
destructor among them needs in turn. -/
def named (p : Program) (ss : List Slot) : List (Key × Answer) :=
  (ss.filter (!·.pure)).flatMap fun s => (((tables p).find s.owner).map fun i =>
    match i.decl.methods.find? fun m => m.matches s.id with
    | some m =>
      if m.outOfLine then [imported s.owner (((m.ids.take 1).headD s.id))]
      else if m.id.name = dtorName then body s.owner else []
    -- An implicit destructor.
    | none => body s.owner).getD []
where
  body (c : String) := lifetime p (outOfLine dtorName) (fun _ => []) (fun _ => []) (p.length + 1) true c

/-- Every base of a class, however deep. -/
def Info.ancestors (i : Info) : List String :=
  (i.bases.map (·.1) ++ i.vbases.map (·.1) ++ i.vinner.map (·.1)).eraseDups

/-- While a base with virtual bases of its own is under construction, the
object has a table of that base's functions, and its type_info, which the
client emits (2.6). It covers the parts with virtual bases and those bases. -/
def constructionTables (p : Program) (bases : List String) : List (Key × Answer) :=
  (bases.filterMap (tables p).find).flatMap fun i =>
    if i.vbases.isEmpty then []
    else named p (i.slots ++ ((i.secondary.filter fun s =>
        ((tables p).find s.base).any (!·.vbases.isEmpty)) ++ i.virtuals).flatMap (·.slots)) ++ typeInfo p p.length i.decl.name

/-- What setting the vptr of a class with no library function to do it needs. -/
def setsVptr (p : Program) (i : Info) : List (Key × Answer) :=
  if !i.dynamic then []
  else if (keyFunction i).isSome then tableImport i
  else named p i.allSlots ++ constructionTables p i.ancestors ++ typeInfo p p.length i.decl.name

/-- [class.dtor]: the destructor runs no code at all. -/
def trivialDtor (p : Program) (i : Info) : Bool :=
  !(i.allSlots.any fun s => s.id.name = dtorName) &&
    (i :: i.ancestors.filterMap (tables p).find).all fun j =>
      !(j.decl.declares dtorName).any (·.userProvided)

/-- What code that destroys a *c* needs from the library. A trivial destructor
sets no vptr. -/
def destroys (p : Program) (complete : Bool) (c : String) : List (Key × Answer) :=
  lifetime p (outOfLine dtorName) (fun i =>
    if trivialDtor p i then [] else setsVptr p i) (fun _ => []) (p.length + 1) complete c

/-- A library function that constructs a base may throw, and the code that
called it then destroys the bases that came before ([except.ctor]). -/
def unwinds (p : Program) : List String → List (Key × Answer)
  | [] => []
  | c :: rest => (if rest.any fun d => !(lifetime p (outOfLine ctorName) (fun _ => [])
      (fun _ => []) (p.length + 1) false d).isEmpty then destroys p false c else []) ++ unwinds p rest

/-- What code that constructs a *c* needs from the library. -/
def constructs (p : Program) (complete : Bool) (c : String) : List (Key × Answer) :=
  lifetime p (outOfLine ctorName) (setsVptr p) (unwinds p) (p.length + 1) complete c

/-- The access a client has to a base, through one or two steps. -/
def reaches (t : Table) : Nat → String → String → Bool
  | 0, _, _ => false
  | fuel + 1, c, b => c = b || ((t.find c).any fun i =>
      i.decl.bases.any fun x => x.access = .pub && reaches t fuel x.name b)

def Program.reaches (p : Program) (c b : String) : Bool :=
  Class.reaches (tables p) (p.length + 1) c b

def callOn (d : Decl) (m : Method) : List (Key × Answer) :=
  if m.outOfLine then [imported d.name m.id] else []

def holds (p : Program) : Use → List (Key × Answer)
  | .make c => match (tables p).find c with
    | some i => (.extent c, .extent i.size i.align) ::
        (constructs p true c ++ destroys p true c)
    | none => []
  | .field c f => match (tables p).find c with
    | some i => toField i f
    | none => []
  | .upcast c b => match (tables p).find c with
    | some i => toBase i b
    | none => []
  | .callVia c id => match (tables p).find c, resolve p c id with
    | some i, some (d, m) => (callSlot i m).getD (callOn d m)
    | _, _ => []
  | .callOn c id => match resolve p c id with
    | some (d, m) => callOn d m
    | none => []
  | .derive c overrides => match (tables p).find c with
    | some i =>
      [(.extent c, .extent i.size i.align), (.table c, i.shape)] ++
        (c :: i.vbases.map (·.1)).flatMap (fun b =>
          constructs p false b ++ destroys p false b) ++
        typeInfo p p.length c ++ constructionTables p (c :: i.ancestors) ++
        -- The derived tables name every function they do not override.
        named p (i.allSlots.filter fun s => !overrides.contains s.id.function)
    | none => []
  | .catchAs c b => [(.handler c b, .matches (p.reaches c b))]
  | .name _ => []

def provides (p : Program) : Key → Option Answer
  | .extent c => ((tables p).find c).map fun i => .extent i.size i.align
  | .member c f => ((tables p).find c).bind fun i => (i.fields.lookup f).map .at
  | .base c b => ((tables p).find c).bind fun i => baseAnswer i b
  | .slot c k => ((tables p).find c).bind fun i => i.slots[k]?.map fun s => .runs s.id
  | .table c => ((tables p).find c).map (·.shape)
  | .vtable c => ((tables p).find c).bind fun i =>
    if i.emitted && !i.decl.hidden then some .exported else none
  | .function c id => if definedFunction p c id then some .exported else none
  | .handler c b => some (.matches (p.reaches c b))

/-- A class is abstract while some table of it has a pure slot ([class.abstract]). -/
def Info.abstract (i : Info) (overrides : List Id := []) : Bool :=
  i.allSlots.any fun s => s.pure && !overrides.contains s.id.function

/-- Every symbol the use leaves undefined has a definition to link against. -/
def links (p : Program) (u : Use) : Bool :=
  (holds p u).all fun k => match k.1 with
    | .vtable _ | .function _ _ => (provides p k.1).isSome
    | _ => true

/-- What the header alone says of a use. -/
def compiles (p : Program) : Use → Option Nat
  | .make c => ((tables p).find c).bind fun i => if i.abstract then none else some 0
  | .field c f => ((tables p).find c).bind fun i =>
    if (i.fields.map (·.1) ++ i.vfields.map (·.1)).contains f &&
      -- Members of a base are reached through the base.
      (p.any fun d => d.fields.any (fun x => x.name = f) && !d.nonPublic.contains f &&
        p.reaches c d.name)
    then some 0 else none
  | .upcast c b => if p.reaches c b then some 0 else none
  | .callVia c id | .callOn c id => (resolve p c id).bind fun (d, m) =>
    if m.access = .pub && p.reaches c d.name then some m.value else none
  | .derive c overrides => ((tables p).find c).bind fun i =>
    if i.decl.isFinal || i.abstract overrides ||
      overrides.any (fun o => match i.allSlots.filter fun s => s.id.function = o with
        | [] => true
        | ss => ss.any fun s => s.isFinal || s.isNoexcept)
    then none else some 0
  | .catchAs c b => some (if p.reaches c b then 1 else 0)
  | .name c => ((tables p).find c).map fun _ => 0

/-- What the rebuilt source yields: it compiles, and it links. -/
def run (p : Program) (u : Use) : Option Nat :=
  if p.valid && links p u then compiles p u else none

def iface : Interface Program where
  Use := Use
  Key := Key
  Answer := Answer
  Result := Nat
  holds := holds
  provides := provides
  run := run
  admitted := Program.admitted

end AbiLean.ApiBasis.Class
