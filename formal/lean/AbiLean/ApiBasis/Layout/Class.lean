import AbiLean.ApiBasis.Function
import AbiLean.ApiBasis.Layout.Interface
import AbiLean.Layout

/-!
# Classes: base subobjects, virtual tables, and calls through them

The Itanium C++ ABI, as far as the edits of `inheritance` and `class_virtual`
reach it:

* 2.4 II: the primary base (the first non-virtual dynamic base) is at offset 0,
  or the class adds a vptr; the other non-virtual bases and then the members
  follow in declaration order; an empty base is at offset 0 and takes no
  space. A base occupies its size without tail padding when the class is not
  POD (`nvsize`).
* 2.4 III: virtual bases follow the non-virtual part in inheritance graph
  order; their offsets are read from the vtable.
* 2.5.2: the primary vtable holds the primary base's slots, each naming its
  final overrider, then a slot for each virtual function the class declares
  that overrides none of them, or whose covariant result needs an adjustment;
  a virtual destructor has two slots. A non-primary dynamic base keeps a table
  of its own.
* 5.2.3: the vtable is defined where the key function is (the first virtual
  function that is neither pure nor inline).

A program is a list of classes, bases before the classes that derive from
them, so one left fold lays every class out. Not modelled, and in no edit
here: a nearly empty virtual base as the primary base, two empty bases of one
type, and bit-fields (`Record`).
-/
namespace AbiLean.ApiBasis.Class
open AbiLean.Layout (FType alignUp)

/-- A member function by what its symbol names beside the class. -/
structure Id where
  name : String
  params : String := ""
  const : Bool := false
  deriving DecidableEq, Repr

structure Method where
  id : Id
  isVirtual : Bool := false
  pure : Bool := false
  inline : Bool := false
  isFinal : Bool := false
  isNoexcept : Bool := false
  /-- The class a pointer result points to, for covariant overriders. -/
  returns : Option String := none
  access : Access := .pub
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
  methods : List Method := []
  isFinal : Bool := false
  /-- Some constructor is user-provided: not POD for layout. -/
  userCtor : Bool := false
  /-- `visibility("hidden")`: the vtable and type_info are not exported. -/
  hidden : Bool := false
  /-- The library itself constructs objects of the class. -/
  constructed : Bool := false
  deriving DecidableEq, Repr

abbrev Program := List Decl

/-- The destructor's two entries: the complete-object and the deleting one. -/
def dtorIds : List Id := [⟨"~", "complete", false⟩, ⟨"~", "deleting", false⟩]

def Method.ids (m : Method) : List Id := if m.id.name = "~" then dtorIds else [m.id]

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
  /-- The members of the virtual bases. -/
  vfields : List (String × Nat)
  slots : List Slot
  /-- The tables of the non-primary dynamic bases. -/
  secondary : List (String × List Slot)
  deriving DecidableEq, Repr

abbrev Table := List Info

def Table.find (t : Table) (c : String) : Option Info := List.find? (fun i => i.decl.name = c) t

def shift (by' : Nat) (xs : List (String × Nat)) : List (String × Nat) :=
  xs.map fun x => (x.1, x.2 + by')

def Info.part (i : Info) : FType := ⟨i.decl.name, i.nvsize, i.nvalign⟩

/-! ## Virtual tables -/

/-- The overrider *m* of class *c* takes over the slot it matches. -/
def override (c : String) (ms : List Method) (s : Slot) : Slot :=
  match ms.find? fun m => m.ids.contains s.id with
  | some m =>
    { s with owner := c, pure := m.pure, isFinal := m.isFinal, isNoexcept := m.isNoexcept }
  | none => s

/-- A covariant result that lives at another address than the overridden one
is returned adjusted, so callers of the overrider need a slot of their own. -/
def adjusted (offsetIn : String → String → Option Nat) (m : Method) (s : Slot) : Bool :=
  match m.returns, s.returns with
  | some d, some b => d ≠ b && offsetIn d b ≠ some 0
  | _, _ => false

def newSlots (offsetIn : String → String → Option Nat) (c : String) (inherited : List Slot)
    (all : List Slot) (ms : List Method) : List Slot :=
  ms.flatMap fun m =>
    let overrides := all.any fun s => m.ids.contains s.id
    if !(m.isVirtual || overrides) then []
    else m.ids.filterMap fun i =>
      match inherited.find? fun s => s.id = i with
      | some s => if adjusted offsetIn m s then
          some { id := i, owner := c, pure := m.pure, isFinal := m.isFinal,
                 isNoexcept := m.isNoexcept, returns := m.returns }
        else none
      | none => some { id := i, owner := c, pure := m.pure, isFinal := m.isFinal,
                       isNoexcept := m.isNoexcept, returns := m.returns }

/-! ## One class -/

/-- Where the parts of a class start: 0, or after the vptr or primary base. -/
def Table.head (primary : Option Info) (dynamic : Bool) : Nat × Nat :=
  match primary with
  | some p => (p.nvsize, p.nvalign)
  | none => if dynamic then (8, 8) else (0, 1)

def describe (t : Table) (d : Decl) : Info :=
  let direct := d.bases.filterMap fun b => (t.find b.name).map (b, ·)
  let nv := (direct.filter fun x => !x.1.isVirtual).map (·.2)
  let inheritedSlots := direct.flatMap fun x => x.2.slots ++ x.2.secondary.flatMap (·.2)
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
  let vparts := virt.map Info.part
  let voffsets := AbiLean.Layout.offsetsFrom nvend vparts
  let align := vparts.foldl (fun a p => max a p.align) nvalign
  let size := alignUp (max 1 (AbiLean.Layout.endFrom nvend vparts)) align
  let bases := basesAt.flatMap fun (i, at') => (i.decl.name, at') :: shift at' i.bases
  -- POD for layout: as large to a derived class as on its own.
  let pod := d.bases.isEmpty && !dynamic && !d.userCtor
  let offsetIn (derived base : String) : Option Nat :=
    if derived = base then some 0
    else if derived = d.name then (bases.find? fun x => x.1 = base).map (·.2)
    else (t.find derived).bind fun i => (i.bases.find? fun x => x.1 = base).map (·.2)
  let inherited := (primary.map (·.slots)).getD []
  { decl := d, dynamic
    empty := !dynamic && d.fields.isEmpty && nv.all (·.empty)
    nvsize := if pod && !d.fields.isEmpty then size else nvend
    nvalign, size, align, bases
    fields := (basesAt.flatMap fun (i, at') => shift at' i.fields) ++ own
    vbases := vnames.zip voffsets
    vfields := (virt.zip voffsets).flatMap fun (i, at') => shift at' i.fields
    slots := inherited.map (override d.name d.methods) ++
      newSlots offsetIn d.name inherited inheritedSlots d.methods
    secondary := (rest ++ virt).filterMap fun i =>
      if i.dynamic then some (i.decl.name, i.slots.map (override d.name d.methods)) else none }

def tables (p : Program) : Table := p.foldl (fun t d => t ++ [describe t d]) []

/-! ## What a client does with a class -/

inductive Use where
  /-- Constructs an object: `C c;`. -/
  | make (cls : String)
  /-- Reads a member, inherited or own. -/
  | field (cls member : String)
  /-- Converts `C *` to `B *`. -/
  | upcast (cls base : String)
  /-- Calls through a pointer or reference: the slot, for a virtual function. -/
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
  | vtable (cls : String)
  | function (cls : String) (id : Id)
  | handler (cls base : String)
  deriving DecidableEq, Repr

inductive Answer where
  | extent (size align : Nat)
  | at (offset : Nat)
  /-- The offset is read from the vtable at run time. -/
  | viaTable
  | runs (id : Id)
  | slots (ids : List Id)
  | exported
  | matches (caught : Bool)
  deriving DecidableEq, Repr

/-- A function the library defines out of line. -/
def Method.exported (m : Method) : Bool := !m.pure && !m.inline

/-- The class that declares the function a call on *c* finds. -/
def finds (t : Table) : Nat → String → Id → Option (Decl × Method)
  | 0, _, _ => none
  | fuel + 1, c, id => (t.find c).bind fun i =>
    match i.decl.methods.find? fun m => m.ids.contains id with
    | some m => some (i.decl, m)
    | none => i.decl.bases.findSome? fun b => finds t fuel b.name id

def lookup (p : Program) (c : String) (id : Id) : Option (Decl × Method) :=
  finds (tables p) p.length c id

def arithmetic (params : String) : Bool := ["int", "long", "double"].contains params

/-- What a call in the source names: the function of these parameter types, or
one its arguments convert to. -/
def named (p : Program) (c : String) (id : Id) : Option (Decl × Method) :=
  match lookup p c id with
  | some x => some x
  | none => if arithmetic id.params then
      ["int", "long", "double"].findSome? fun t => lookup p c { id with params := t }
    else none

/-- The key function: the first virtual function neither pure nor inline. -/
def keyFunction (i : Info) : Option Method :=
  i.decl.methods.find? fun m => m.exported && i.slots.any fun s => m.ids.contains s.id

def vtableExported (i : Info) : Bool :=
  i.dynamic && !i.decl.hidden && ((keyFunction i).isSome || i.decl.constructed)

def slotIndex : List Slot → Id → Option Nat
  | [], _ => none
  | s :: ss, id => if s.id = id then some 0 else (slotIndex ss id).map (· + 1)

def baseAnswer (i : Info) (b : String) : Option Answer :=
  if (i.vbases.map (·.1)).contains b then some .viaTable
  else (i.bases.find? fun x => x.1 = b).map fun x => .at x.2

def callVia (i : Info) (id : Id) : List (Key × Answer) :=
  match slotIndex i.slots id with
  | some k => [(.slot i.decl.name k, .runs id)]
  | none =>
    match i.secondary.find? fun s => s.2.any fun x => x.id = id with
    | some (b, ss) =>
      ((baseAnswer i b).map (Key.base i.decl.name b, ·)).toList ++
        ((slotIndex ss id).map fun k => (Key.slot b k, Answer.runs id)).toList
    | none => []

def callOn (p : Program) (c : String) (id : Id) : List (Key × Answer) :=
  match lookup p c id with
  | some (d, m) => if m.exported then [(.function d.name id, .exported)] else []
  | none => []

/-- The access a client has to a base, through one or two steps. -/
def reaches (t : Table) : Nat → String → String → Bool
  | 0, _, _ => false
  | fuel + 1, c, b => c = b || ((t.find c).any fun i =>
      i.decl.bases.any fun x => x.access = .pub && reaches t fuel x.name b)

def Program.reaches (p : Program) (c b : String) : Bool :=
  Class.reaches (tables p) (p.length + 1) c b

def holds (p : Program) : Use → List (Key × Answer)
  | .make c => match (tables p).find c with
    | some i => (.extent c, .extent i.size i.align) ::
        if vtableExported i then [(.vtable c, .exported)] else []
    | none => []
  | .field c f => match (tables p).find c with
    | some i => ((((i.fields ++ i.vfields).find? fun x => x.1 = f)).map fun x =>
        (Key.member c f, if i.fields.any (fun y => y.1 = f) then .at x.2 else .viaTable)).toList
    | none => []
  | .upcast c b => match (tables p).find c with
    | some i => ((baseAnswer i b).map (Key.base c b, ·)).toList
    | none => []
  | .callVia c id => match (tables p).find c with
    | some i => if (callVia i id).isEmpty then callOn p c id else callVia i id
    | none => []
  | .callOn c id => callOn p c id
  | .derive c overrides => match (tables p).find c with
    | some i =>
      [(.extent c, .extent i.size i.align), (.table c, .slots (i.slots.map (·.id)))] ++
        -- The derived vtable names every function it does not override.
        (i.slots.filter fun s => !overrides.contains s.id && !s.pure &&
            (lookup p c s.id).any fun x => x.2.exported).map fun s =>
          (Key.function s.owner s.id, Answer.exported)
    | none => []
  | .catchAs c b => [(.handler c b, .matches (p.reaches c b))]
  | .name _ => []

def provides (p : Program) : Key → Option Answer
  | .extent c => ((tables p).find c).map fun i => .extent i.size i.align
  | .member c f => ((tables p).find c).bind fun i =>
    (((i.fields ++ i.vfields).find? fun x => x.1 = f)).map fun x =>
      if i.fields.any (fun y => y.1 = f) then .at x.2 else .viaTable
  | .base c b => ((tables p).find c).bind fun i => baseAnswer i b
  | .slot c k => ((tables p).find c).bind fun i => i.slots[k]?.map fun s => .runs s.id
  | .table c => ((tables p).find c).map fun i => .slots (i.slots.map (·.id))
  | .vtable c => ((tables p).find c).bind fun i =>
    if vtableExported i then some .exported else none
  | .function c id => ((tables p).find c).bind fun i =>
    ((i.decl.methods.find? fun m => m.ids.contains id).filter (·.exported)).map fun _ => .exported
  | .handler c b => some (.matches (p.reaches c b))

/-- A class is abstract while some table of it has a pure slot ([class.abstract]). -/
def Info.abstract (i : Info) (overrides : List Id := []) : Bool :=
  (i.slots ++ i.secondary.flatMap (·.2)).any fun s => s.pure && !overrides.contains s.id

def run (p : Program) : Use → Option Nat
  | .make c => ((tables p).find c).bind fun i =>
    -- A hidden vtable leaves the client's constructor without a definition.
    if i.abstract || (i.decl.hidden && i.dynamic) then none else some 0
  | .field c f => ((tables p).find c).bind fun i =>
    if ((i.fields ++ i.vfields).map (·.1)).contains f &&
      -- Members of a base are reached through the base.
      (i.decl.fields.any (fun x => x.name = f) ||
        p.any fun d => d.fields.any (fun x => x.name = f) && p.reaches c d.name)
    then some 0 else none
  | .upcast c b => if p.reaches c b then some 0 else none
  | .callVia c id => (named p c id).bind fun (d, m) =>
    if m.access = .pub && p.reaches c d.name then some 0 else none
  -- A direct call links only against a definition.
  | .callOn c id => (named p c id).bind fun (d, m) =>
    if m.access = .pub && p.reaches c d.name && !m.pure then some 0 else none
  | .derive c overrides => ((tables p).find c).bind fun i =>
    let slots := i.slots ++ i.secondary.flatMap (·.2)
    if i.decl.isFinal || (i.decl.hidden && i.dynamic) || i.abstract overrides ||
      overrides.any (fun o => !slots.any fun s => s.id = o && !s.isFinal && !s.isNoexcept)
    then none else some 0
  | .catchAs c b => some (if p.reaches c b then 1 else 0)
  | .name c => ((tables p).find c).map fun _ => 0

def iface : Interface Program where
  Use := Use
  Key := Key
  Answer := Answer
  Result := Nat
  holds := holds
  provides := provides
  run := run

/-! ## Slots, for every table -/

theorem slotIndex_spec {ss : List Slot} {id : Id} {k : Nat} (h : slotIndex ss id = some k) :
    (ss[k]?).map (·.id) = some id := by
  induction ss generalizing k with
  | nil => cases h
  | cons s ss ih =>
    unfold slotIndex at h
    split at h
    · next e => cases h; simp [e]
    · cases g : slotIndex ss id with
      | none => simp [g] at h
      | some j =>
        simp only [g, Option.map_some', Option.some.injEq] at h
        rw [← h]
        simpa using ih g

/-- Appending leaves the index of every slot. -/
theorem slotIndex_append (a b : List Slot) {id : Id} {k : Nat} (h : slotIndex a id = some k) :
    slotIndex (a ++ b) id = some k := by
  induction a generalizing k with
  | nil => cases h
  | cons s ss ih =>
    simp only [List.cons_append, slotIndex] at h ⊢
    split at h
    · next e => simp [e, h]
    · next e =>
      cases g : slotIndex ss id with
      | none => simp [g] at h
      | some j => simp only [g] at h; simp only [e, if_false, List.append_eq, ih g]; exact h

/-- Slots behind a list that does not hold the function are its length later. -/
theorem slotIndex_behind (a b : List Slot) {id : Id} (absent : slotIndex a id = none) :
    slotIndex (a ++ b) id = (slotIndex b id).map (· + a.length) := by
  induction a with
  | nil => simp
  | cons s ss ih =>
    simp only [slotIndex] at absent
    split at absent
    · cases absent
    · next e =>
      have none : slotIndex ss id = none := by
        cases g : slotIndex ss id <;> simp_all
      simp only [List.cons_append, slotIndex, e, if_false, List.append_eq, ih none,
        Option.map_map, List.length_cons]
      congr 1

/-- **An inserted slot moves every later one by one**, and the index the old
client compiled in now names another function. -/
theorem insert_moves_later (a b : List Slot) (x : Slot) {id : Id} {k : Nat}
    (new : x.id ≠ id) (before : slotIndex a id = none) (h : slotIndex (a ++ b) id = some k) :
    slotIndex (a ++ x :: b) id = some (k + 1) ∧
      ((a ++ x :: b)[k]?).map (·.id) ≠ some id := by
  rw [slotIndex_behind a b before] at h
  cases g : slotIndex b id with
  | none => simp [g] at h
  | some j =>
    simp only [g, Option.map_some', Option.some.injEq] at h
    refine ⟨by rw [slotIndex_behind a _ before]; simp [slotIndex, new, g, ← h]; omega, ?_⟩
    rw [← h, List.getElem?_append_right (by omega), Nat.add_sub_cancel]
    cases j with
    | zero => simpa using new
    | succ j =>
      -- A slot before the first match does not match.
      have first : ∀ (l : List Slot) (j : Nat), slotIndex l id = some (j + 1) →
          (l[j]?).map (·.id) ≠ some id := by
        intro l
        induction l with
        | nil => intro j h; cases h
        | cons s ss ih =>
          intro j h
          simp only [slotIndex] at h
          split at h
          · cases h
          · next e =>
            cases q : slotIndex ss id with
            | none => simp [q] at h
            | some i =>
              simp only [q, Option.map_some', Option.some.injEq] at h
              have hi : i = j := by omega
              subst hi
              cases i with
              | zero => simpa using e
              | succ i => simpa using ih i q
      simpa using first b j g

/-! ## Calls and derived classes, for every program -/

theorem find_name {t : Table} {c : String} {i : Info} (h : t.find c = some i) :
    i.decl.name = c := by simpa using List.find?_some h

/-- **A client that calls a virtual function through slot *k* keeps running
iff slot *k* of the new table still is that function.** -/
theorem virtual_call_keeps_iff (o n : Program) (c : String) (id : Id) (i : Info) (k : Nat)
    (was : (tables o).find c = some i) (slot : slotIndex i.slots id = some k) :
    iface.old o n [.callVia c id] = .keeps ↔
      (((tables n).find c).bind fun j => (j.slots[k]?).map (·.id)) = some id := by
  rw [Interface.old_keeps_iff]
  have hold : holds o (.callVia c id) = [(.slot c k, .runs id)] := by
    simp [holds, was, callVia, slot, find_name was]
  constructor
  · intro h
    have mem : (Key.slot c k, Answer.runs id) ∈ holds o (.callVia c id) := by
      rw [hold]; exact List.mem_singleton.mpr rfl
    have := h (.callVia c id) (List.mem_singleton.mpr rfl) _ mem
    simp only [iface, provides] at this
    cases f : (tables n).find c with
    | none => simp [f] at this
    | some j =>
      cases g : j.slots[k]? with
      | none => simp [f, g] at this
      | some s => simpa [f, g] using this
  · intro h u hu key hk
    cases List.mem_singleton.mp hu
    have hk : key ∈ holds o (.callVia c id) := hk
    rw [hold] at hk
    cases List.mem_singleton.mp hk
    simp only [iface, provides]
    cases f : (tables n).find c with
    | none => simp [f] at h
    | some j =>
      cases g : j.slots[k]? with
      | none => simp [f, g] at h
      | some s => simpa [f, g] using h

/-- **A virtual function appended after the last slot keeps every call.** -/
theorem appended_virtual_keeps_calls (o n : Program) (c : String) (id : Id) (i j : Info)
    (more : List Slot) (k : Nat) (was : (tables o).find c = some i)
    (is : (tables n).find c = some j) (grew : j.slots = i.slots ++ more)
    (slot : slotIndex i.slots id = some k) :
    iface.old o n [.callVia c id] = .keeps := by
  rw [virtual_call_keeps_iff o n c id i k was slot, is]
  simp only [Option.some_bind, grew]
  exact slotIndex_spec (slotIndex_append _ more slot)

theorem override_append (c : String) (ms : List Method) (m : Method) (s : Slot)
    (fresh : m.ids.contains s.id = false) : override c (ms ++ [m]) s = override c ms s := by
  simp only [override, List.find?_append]
  cases ms.find? (fun m => m.ids.contains s.id) with
  | some x => rfl
  | none => simp only [List.find?, fresh, Option.none_or]

/-- **A virtual function declared last that overrides nothing takes a slot
after every other one**: no old slot of the class changes. -/
theorem appended_method_appends_slots (t : Table) (d : Decl) (m : Method)
    (dynamic : d.methods.any (·.isVirtual) = true)
    (fresh : ∀ b ∈ d.bases, ∀ i, t.find b.name = some i →
      ∀ s ∈ i.slots, m.ids.contains s.id = false) :
    ∃ more, (describe t { d with methods := d.methods ++ [m] }).slots =
      (describe t d).slots ++ more := by
  apply Exists.intro
  · simp only [describe, List.any_append, dynamic, Bool.true_or, newSlots, List.flatMap_append,
      ← List.append_assoc]
    refine congrArg (· ++ _) (congrArg (· ++ _) (List.map_congr_left ?_))
    intro s hs
    apply override_append
    cases p : List.find? (fun x => x.dynamic) (((d.bases.filterMap fun b =>
        (t.find b.name).map (b, ·)).filter fun x => !x.1.isVirtual).map (·.2)) with
    | none => simp [p] at hs
    | some i =>
      simp only [p, Option.map_some', Option.getD_some] at hs
      have mem := List.mem_of_find?_eq_some p
      obtain ⟨x, hx, rfl⟩ := List.mem_map.mp mem
      obtain ⟨b, hb, e⟩ := List.mem_filterMap.mp (List.mem_filter.mp hx).1
      cases g : t.find b.name with
      | none => simp [g] at e
      | some j =>
        simp only [g, Option.map_some', Option.some.injEq] at e
        subst e
        exact fresh b hb j g s hs

/-- **One inserted before the called slot breaks the call.** -/
theorem inserted_virtual_breaks_calls (o n : Program) (c : String) (id : Id) (i j : Info)
    (a b : List Slot) (x : Slot) (k : Nat) (was : (tables o).find c = some i)
    (is : (tables n).find c = some j) (old : i.slots = a ++ b) (new : j.slots = a ++ x :: b)
    (other : x.id ≠ id) (before : slotIndex a id = none)
    (slot : slotIndex i.slots id = some k) :
    iface.old o n [.callVia c id] = .breaks := by
  cases h : iface.old o n [.callVia c id] with
  | breaks => rfl
  | keeps =>
    rw [virtual_call_keeps_iff o n c id i k was slot, is] at h
    simp only [Option.some_bind, new] at h
    exact absurd h (insert_moves_later a b x other before (old ▸ slot)).2

/-- **A class the client derives from breaks with any change of the slot
list**: the library calls by the new list, the client's vtable has the old. -/
theorem derived_class_breaks (o n : Program) (c : String) (overrides : List Id) (i j : Info)
    (uses : List Use) (used : .derive c overrides ∈ uses)
    (was : (tables o).find c = some i) (is : (tables n).find c = some j)
    (ne : j.slots.map (·.id) ≠ i.slots.map (·.id)) :
    iface.old o n uses = .breaks :=
  iface.old_breaks_of o n uses _ (.table c, .slots (i.slots.map (·.id))) used
    (by simp [iface, holds, was]) (by simp [iface, provides, is, ne])

/-- So even an appended virtual function breaks a client that derives. -/
theorem appended_virtual_breaks_derived (o n : Program) (c : String) (overrides : List Id)
    (i j : Info) (s : Slot) (more : List Slot) (uses : List Use)
    (used : .derive c overrides ∈ uses) (was : (tables o).find c = some i)
    (is : (tables n).find c = some j) (grew : j.slots = i.slots ++ s :: more) :
    iface.old o n uses = .breaks :=
  derived_class_breaks o n c overrides i j uses used was is (by
    rw [grew, List.map_append]
    intro h
    have := congrArg List.length h
    simp at this)

/-- A pure function the client's class does not override leaves it abstract. -/
theorem pure_virtual_rejects_derived (o n : Program) (c : String) (overrides : List Id)
    (j : Info) (s : Slot) (uses : List Use) (used : .derive c overrides ∈ uses)
    (is : (tables n).find c = some j) (mem : s ∈ j.slots) (pure : s.pure = true)
    (missing : overrides.contains s.id = false) :
    iface.new o n uses = .rejects :=
  iface.ill_formed_use_rejects o n uses _ used (by
    have : j.abstract overrides = true :=
      List.any_eq_true.mpr ⟨s, List.mem_append_left _ mem, by simp only [pure, missing]; rfl⟩
    simp [iface, run, is, this])

/-- The same tables, layouts and exports keep every client of a program. -/
theorem same_tables_keep (o n : Program) (uses : List Use)
    (same : ∀ k, provides n k = provides o k)
    (sound : iface.Sound o uses) : iface.old o n uses = .keeps :=
  iface.same_library_keeps o n same uses sound

/-! ## Base subobjects -/

theorem alignUp_strict (s s' a : Nat) (ha : 0 < a) (grew : s + a ≤ s') :
    alignUp s a < alignUp s' a := by
  have := AbiLean.Layout.alignUp_lt s a ha
  have := AbiLean.Layout.le_alignUp s' a ha
  omega

/-- A class without virtual functions puts its first member behind its base. -/
theorem member_after_base (t : Table) (c : String) (b : Info) (f : FType) (fs : List FType)
    (found : t.find b.decl.name = some b) (solid : b.empty = false) (static : b.dynamic = false)
    (novirtual : b.vbases = []) :
    (describe t { name := c, bases := [⟨b.decl.name, false, .pub⟩], fields := f :: fs }).fields.drop
        b.fields.length =
      (f.name, alignUp b.nvsize f.align) ::
        (fs.map (·.name)).zip (AbiLean.Layout.offsetsFrom (alignUp b.nvsize f.align + f.size) fs) := by
  have zero : alignUp 0 b.nvalign = 0 := by
    unfold alignUp
    rcases Nat.eq_zero_or_pos b.nvalign with h | h
    · simp [h]
    · rw [Nat.div_eq_of_lt (by omega)]; simp
  simp [describe, found, solid, static, novirtual, Table.head, Info.part, List.eraseDups,
    List.eraseDups.loop, AbiLean.Layout.offsetsFrom, zero, shift, List.filter]

/-- **A base that grows by at least the member's alignment moves the first
member of every such derived class.** -/
theorem base_growth_moves_member (t t' : Table) (c : String) (b b' : Info) (f : FType)
    (fs : List FType) (found : t.find b.decl.name = some b)
    (found' : t'.find b'.decl.name = some b')
    (solid : b.empty = false) (solid' : b'.empty = false)
    (static : b.dynamic = false) (static' : b'.dynamic = false)
    (novirtual : b.vbases = []) (novirtual' : b'.vbases = [])
    (ha : 0 < f.align) (grew : b.nvsize + f.align ≤ b'.nvsize) :
    ∃ at₀ at₁ rest rest',
      (describe t { name := c, bases := [⟨b.decl.name, false, .pub⟩], fields := f :: fs }).fields.drop
        b.fields.length = (f.name, at₀) :: rest ∧
      (describe t' { name := c, bases := [⟨b'.decl.name, false, .pub⟩], fields := f :: fs }).fields.drop
        b'.fields.length = (f.name, at₁) :: rest' ∧ at₀ < at₁ :=
  ⟨_, _, _, _, member_after_base t c b f fs found solid static novirtual,
    member_after_base t' c b' f fs found' solid' static' novirtual',
    alignUp_strict _ _ _ ha grew⟩

/-- A member that moves breaks every client that reads it. -/
theorem moved_member_breaks (o n : Program) (uses : List Use) (c f : String) (x : Answer)
    (used : .field c f ∈ uses) (held : (.member c f, x) ∈ holds o (.field c f))
    (moved : provides n (.member c f) ≠ some x) : iface.old o n uses = .breaks :=
  iface.old_breaks_of o n uses _ _ used held moved

end AbiLean.ApiBasis.Class
