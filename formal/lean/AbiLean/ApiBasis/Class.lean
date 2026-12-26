import AbiLean.ApiBasis.Function

/-!
# Classes: special members, construction, conversion and operators

A class is its members and its fields. Which special members the compiler
adds follows from the declared ones ([class.default.ctor], [class.copy.ctor],
[class.dtor]). An added member is emitted by the client, an out-of-line one by
the library. A class passed by value goes in registers or by address after the
triviality of those members (Itanium C++ ABI 3.1.1); no symbol holds that, so
it is part of the `CallContract`.
-/
namespace AbiLean.ApiBasis

/-- Which function of a class a declaration is. -/
inductive Role where
  | ctor | dtor | assign | convert | method
  deriving DecidableEq, Repr

inductive Origin where
  /-- Declared, with a body of its own. -/
  | user
  /-- `= default` on its first declaration: declared, not user-provided. -/
  | defaulted
  /-- Declared by nobody: the compiler adds it. -/
  | implicit
  deriving DecidableEq, Repr

structure Member where
  role : Role
  fn : Fn
  origin : Origin := .user
  /-- The element type of a `std::initializer_list` constructor. -/
  list : Option Ty := none
  deriving DecidableEq, Repr

/-- `= delete` on the first declaration does not make a member user-provided. -/
def Member.userProvided (m : Member) : Bool :=
  m.origin = .user && m.fn.placement ≠ .deleted

structure Field where
  ty : Ty
  access : Access := .pub
  deriving DecidableEq, Repr

structure Class where
  name : String
  members : List Member := []
  fields : List Field := []
  /-- Fields of class type, whose special members the implicit ones call. -/
  parts : List String := []
  /-- The move operations written by the compiler that a part does not allow:
  [over.match.funcs]/8 leaves them out of every choice. `Header.expanded` finds
  them. -/
  immovable : List Role := []
  deriving DecidableEq, Repr

/-- One release: its classes and free functions. -/
structure Header where
  classes : List Class := []
  free : List Fn := []
  /-- Free functions whose result the caller frees with `delete[]`. -/
  arrays : List String := []
  /-- The client compiles as C++20: aggregates and `<=>` differ. -/
  cxx20 : Bool := false
  /-- The typedefs its declarations are spelled with. -/
  typedefs : Typedefs := []

def Member.expand (as : Typedefs) (m : Member) : Member :=
  { m with fn := m.fn.expand as, list := m.list.map (Ty.expand as) }

/-- The header with every typedef replaced by its target. -/
def Header.spelled (h : Header) : Header :=
  { h with
    free := h.free.map (·.expand h.typedefs)
    classes := h.classes.map fun c =>
      { c with members := c.members.map (·.expand h.typedefs)
               fields := c.fields.map fun f => { f with ty := f.ty.expand h.typedefs } } }

/-! ## Special members -/

/-- An object of the class, as an argument. -/
def Class.object (c : Class) (lvalue : Bool) : Arg := { ty := .named c.name, lvalue }
def Class.copied (c : Class) : List Ty := [.ref (.const (.named c.name))]
def Class.moved (c : Class) : List Ty := [.rref (.named c.name)]

def Class.declares (c : Class) (r : Role) (ps : List Ty) : Bool :=
  c.members.any fun m => m.role = r && m.fn.params = ps

def Class.implicit (c : Class) (role : Role) (name : String) (ps : List Ty)
    (deleted := false) : Member :=
  { role, origin := .implicit
    fn := { scope := [c.name], name, params := ps, member := true, isNoexcept := true
            ret := if role = .assign then .ref (.named c.name) else .void
            placement := if deleted then .deleted else .client } }

def Class.dtorDeclared (c : Class) : Bool := c.members.any (·.role = .dtor)
def Class.ctorDeclared (c : Class) : Bool := c.members.any (·.role = .ctor)

/-- A declared move deletes the implicit copy operations ([class.copy.ctor]/6). -/
def Class.moveDeclared (c : Class) : Bool :=
  c.declares .ctor c.moved || c.declares .assign c.moved
def Class.copyDeclared (c : Class) : Bool :=
  c.declares .ctor c.copied || c.declares .assign c.copied

/-- Moves are added only beside no declared copy, move or destructor. -/
def Class.movesImplicitly (c : Class) : Bool :=
  !c.moveDeclared && !c.copyDeclared && !c.dtorDeclared

def Class.added (c : Class) : List Member :=
  (if c.ctorDeclared then [] else [c.implicit .ctor c.name []]) ++
  (if c.declares .ctor c.copied then []
    else [c.implicit .ctor c.name c.copied c.moveDeclared]) ++
  (if c.declares .assign c.copied then []
    else [c.implicit .assign "operator=" c.copied c.moveDeclared]) ++
  (if c.movesImplicitly then
    [c.implicit .ctor c.name c.moved, c.implicit .assign "operator=" c.moved] else []) ++
  (if c.dtorDeclared then [] else [c.implicit .dtor ("~" ++ c.name) []])

/-- A move written by the compiler that a part does not allow. -/
def Class.lacks (c : Class) (m : Member) : Bool :=
  m.origin ≠ .user && m.fn.params = c.moved && m.role ∈ c.immovable

def Class.all (c : Class) : List Member := (c.members ++ c.added).filter (!c.lacks ·)
def Class.of (c : Class) (r : Role) : List Member := c.all.filter (·.role = r)

/-- The members the rule for passing by value reads. -/
def Class.callMembers (c : Class) : List Member :=
  c.all.filter fun m =>
    m.role = .dtor || (m.role = .ctor && (m.fn.params = c.copied || m.fn.params = c.moved))

/-- [dcl.init.aggr]: no user-provided or explicit constructor before C++20, no
declared one since, and no field a client may not name. -/
def Class.aggregate (c : Class) (cxx20 : Bool) : Bool :=
  !(c.members.any fun m => m.role = .ctor && (cxx20 || m.userProvided || m.fn.isExplicit)) &&
    c.fields.all (·.access = .pub)

def Header.find (h : Header) (name : String) : Option Class :=
  h.classes.find? (·.name = name)

def Header.partsOf (h : Header) (c : Class) : List Class := c.parts.filterMap h.find

/-! ## Choosing one -/

/-- The one candidate whose conversions beat every other's, if there is one. -/
def best {α : Type} [DecidableEq α] (cs : List (List Ics × α)) : Option α :=
  (unique (fun c d => wins c.1 d.1) cs).map (·.2)

def bestMember (o : Option Object) (args : List Arg) (ms : List Member) : Option Member :=
  best (ms.filterMap fun m => (viable o args m.fn).map (·, m))

/-- `T x(args)`, `T x = arg`, `T x{args}`, `T x = {args}`. -/
inductive Init where
  | direct | copy | list | copyList
  deriving DecidableEq, Repr

def takesList (args : List Arg) (m : Member) : Bool :=
  match m.list with
  | some t => args.all fun a => (conversion a t).isSome
  | none => false

/-- [over.match.ctor], [over.match.list]: copy-initialization considers no
explicit constructor, copy-list-initialization may not choose one, and list
initialization tries `std::initializer_list` constructors first. -/
def chooseCtor (c : Class) (form : Init) (args : List Arg) : Option Member :=
  let ctors := c.of .ctor
  match form with
  | .direct => bestMember (some {}) args ctors
  | .copy => bestMember (some {}) args (ctors.filter (!·.fn.isExplicit))
  | .list | .copyList =>
    let picked := match ctors.filter (takesList args) with
      | [] => bestMember (some {}) args ctors
      | [m] => some m
      | _ => none
    picked.filter fun m => form = .list || !m.fn.isExplicit

/-- What a copy or move the compiler writes hands to the same operation of a
part, whatever object it was itself given: a copy reads its source as `const`. -/
def partArgs (c p : Class) (m : Member) : List Arg :=
  if m.origin = .user then []
  else if m.fn.params = c.moved then [p.object false]
  else if m.fn.params = c.copied then [{ ty := .const (.named p.name), lvalue := true }]
  else []

/-- The member of a part that a member written by the compiler calls. -/
def counterpart (c p : Class) (m : Member) : Option Member :=
  if m.role = .dtor then (p.of .dtor).head? else chooseCtor p .direct (partArgs c p m)

/-- A constructor or destructor written by the compiler is deleted when a part
has none to call ([class.copy.ctor]/10). The number bounds how deep parts nest. -/
def Header.deletes (h : Header) : Nat → Class → Member → Bool
  | 0, _, _ => true
  | n + 1, c, m => m.fn.placement = .deleted ||
      m.origin ≠ .user && (h.partsOf c).any fun p =>
        (counterpart c p m).all fun k => !usable k.fn || h.deletes n p k

def Header.nontrivialMember (h : Header) : Nat → Class → Member → Bool
  | 0, _, _ => false
  | n + 1, c, m => !h.deletes (n + 1) c m &&
      (m.userProvided || (h.partsOf c).any fun p =>
        (counterpart c p m).any (h.nontrivialMember n p))

/-- Itanium 3.1.1, "non-trivial for the purposes of calls": a non-trivial copy
constructor, move constructor or destructor that is not deleted, or no usable
copy and move constructor at all. -/
def nontrivial (h : Header) (n : Nat) (c : Class) : Bool :=
  c.callMembers.any (h.nontrivialMember n c) ||
    (c.callMembers.filter (·.role = .ctor)).all (h.deletes n c)

/-! ## Symbols and contracts -/

/-- Which entry point: `C1`/`D1` for a complete object, `C2`/`D2` for a base
subobject (Itanium 5.1.4.3), or the target type of `cv <type>`. -/
inductive Entry where
  | plain | complete | base | cv (to : Ty)
  deriving DecidableEq, Repr

inductive Pass where
  | slot (s : Ty.Slot)
  /-- The address of a temporary the caller makes. -/
  | address
  /-- A copy on the stack. -/
  | stack
  deriving DecidableEq, Repr

structure CallContract where
  thisPassed : Bool
  params : List Pass
  result : Pass
  /-- An array the callee allocates starts with an element count. -/
  cookie : Bool := false
  deriving DecidableEq, Repr

abbrev Import := (Sym × Entry) × CallContract

/-- Parts nest no deeper than there are classes. -/
def Header.depth (h : Header) : Nat := h.classes.length + 1

/-- AMD64 psABI 3.2.3: a part that is non-trivial itself has class MEMORY, and
the object around it with it. -/
def Header.holdsNontrivial (h : Header) : Nat → Class → Bool
  | 0, _ => false
  | n + 1, c => (h.partsOf c).any fun p => nontrivial h h.depth p || h.holdsNontrivial n p

def pass (h : Header) (t : Ty) : Pass :=
  match t.param with
  | .named n =>
    match h.find n with
    | some c =>
      if nontrivial h h.depth c then .address
      else if h.holdsNontrivial h.depth c then .stack else .slot (.record n)
    | none => .slot (.record n)
  | t => .slot t.slot

/-- What does not come back in registers is written where the caller says. -/
def passBack (h : Header) (t : Ty) : Pass :=
  match pass h t with
  | .stack => .address
  | p => p

/-- Itanium 2.7: `new T[n]` stores `n` when `delete[]` needs it, for a
destructor to run or for a sized deallocation function of the class. -/
def cookie (h : Header) (c : Class) : Bool :=
  c.members.any (fun m => m.fn.name = "operator delete[]" && m.fn.params.length = 2) ||
    runsDtor h.depth c
where
  runsDtor : Nat → Class → Bool
    | 0, _ => false
    | n + 1, c => (c.of .dtor).any (·.userProvided) || (h.partsOf c).any (runsDtor n)

def pointee (h : Header) : Ty → Option Class
  | .ptr (.named n) => h.find n
  | _ => none

def Fn.callContract (h : Header) (f : Fn) : CallContract :=
  { thisPassed := f.member, params := f.params.map (pass h), result := passBack h f.ret
    cookie := f.name ∈ h.arrays && ((pointee h f.ret).map (cookie h)).getD false }

def Member.entries (m : Member) : List Entry :=
  match m.role with
  | .ctor | .dtor => [.complete, .base]
  | .convert => [.cv m.fn.ret]
  | _ => [.plain]

def fnImport (h : Header) (e : Entry) (f : Fn) : Import := ((f.sym, e), f.callContract h)

def Header.exports (h : Header) : Library (Sym × Entry) CallContract :=
  (h.classes.flatMap fun c =>
    (c.members.filter (·.fn.placement = .library)).flatMap fun m =>
      m.entries.map fun e => fnImport h e m.fn) ++
  (h.free.filter (·.placement = .library)).map (fnImport h .plain)

/-! ## The client's expressions -/

/-- What an expression adds to the output, and the library functions it calls. -/
structure Step where
  value : Int := 0
  imports : List Import := []

def Step.and (a b : Step) : Step := ⟨a.value + b.value, a.imports ++ b.imports⟩

/-- Every step, or `none` when one is ill-formed. -/
def steps (xs : List (Option Step)) : Option Step :=
  xs.foldr (fun x acc => x.bind fun a => acc.map a.and) (some {})

def callFn (h : Header) (e : Entry) (given : Nat) (f : Fn) : Option Step :=
  if usable f then
    some { value := f.value + defaulted f given
           imports := if f.placement = .library then [fnImport h e f] else [] }
  else none

/-- [dcl.init.list]/3.2: one object of the class itself is copied, not taken for
the first field. -/
def Class.copies (c : Class) (args : List Arg) : Bool :=
  args.length = 1 && args.all (·.ty.param = .named c.name)

/-- So `{t}` means what `t` does. -/
def Init.ofCopy : Init → Init
  | .list => .direct
  | .copyList => .copy
  | f => f

/-- Whether the arguments initialize the fields, with no constructor chosen:
from a list, and since C++20 also from `(args)` when no constructor is viable
([dcl.init.general]/16.6.2.2). -/
def Class.fieldwise (c : Class) (cxx20 : Bool) (form : Init) (args : List Arg) : Bool :=
  c.aggregate cxx20 && !c.copies args &&
    (form = .list || form = .copyList || cxx20 && form = .direct && args ≠ [] &&
      (c.of .ctor).all fun m => (viable (some {}) args m.fn).isNone)

/-- Initialize an object of `c` through entry `e`. A constructor the client
emits initializes the parts itself. -/
def init (h : Header) (e : Entry) : Nat → Class → Init → List Arg → Option Step
  | 0, _, _, _ => none
  | n + 1, c, form, args =>
    if c.fieldwise h.cxx20 form args then
      -- [dcl.init.aggr]/5: a part without an initializer is initialized from `{}`.
      if args.length ≤ c.fields.length &&
          ((args.zip c.fields).all fun (a, f) => (conversion a f.ty).isSome) then
        steps ((h.partsOf c).map fun p =>
          init h .complete n p (if form = .direct then .direct else .copyList) [])
      else none
    else (chooseCtor c (if c.copies args then form.ofCopy else form) args).bind fun m =>
      steps (callFn h e args.length m.fn ::
        if m.fn.placement = .library then [] else
          (h.partsOf c).map fun p => init h .complete n p .direct (partArgs c p m))

/-- Destroy an object; a destructor the client emits destroys the parts. -/
def destroy (h : Header) (e : Entry) : Nat → Class → Option Step
  | 0, _ => none
  | n + 1, c => (c.of .dtor).head?.bind fun m =>
    steps (callFn h e 0 m.fn ::
      if m.fn.placement = .library then [] else (h.partsOf c).map (destroy h .complete n))

/-- Assign `a` to an object of `c`; an assignment the client emits assigns the
parts. -/
def assign (h : Header) : Nat → Class → Arg → Option Step
  | 0, _, _ => none
  | n + 1, c, a => (bestMember (some {}) [a] (c.of .assign)).bind fun m =>
    steps (callFn h .plain 1 m.fn ::
      (h.partsOf c).flatMap fun p => (partArgs c p m).map (assign h n p))

/-- Whether a part prevents the move `r` that the compiler writes for `c`. -/
def Header.blocks (h : Header) (c : Class) (r : Role) : Bool :=
  (h.partsOf c).any fun p =>
    if r = .assign then (assign h h.depth p (p.object false)).isNone
    else (init h .complete h.depth p .direct [p.object false]).isNone ||
      (destroy h .complete h.depth p).isNone

/-- The header as a compiler reads it. A class follows from its parts, so one
round for each class settles all of them. -/
def Header.expanded (h : Header) : Header :=
  h.classes.foldl (fun g _ => { g with
    classes := g.classes.map fun c => { c with immovable := [.ctor, .assign].filter (g.blocks c) } })
    h.spelled

/-- [except.spec]/7: a member the compiler writes may throw when one it calls
for a part may, and so may a destructor that says nothing. -/
def Header.nothrow (h : Header) : Nat → Class → Member → Bool
  | 0, _, _ => false
  | n + 1, c, m =>
    (m.origin ≠ .user || m.fn.isNoexcept) &&
      ((m.origin = .user && m.role ≠ .dtor) || (h.partsOf c).all fun p =>
        if m.role = .dtor then (p.of .dtor).head?.any fun d => h.nothrow n p d
        else
          (chooseCtor p .direct (partArgs c p m)).any fun k => h.nothrow n p k)

/-- A by-value argument of class type is a new object, destroyed after the call. -/
def makeArg (h : Header) (a : Arg) (t : Ty) : Option Step :=
  match t with
  | .named n =>
    match h.find n with
    | some c => steps [init h .complete h.depth c .copy [a], destroy h .complete h.depth c]
    | none => some {}
  | _ => some {}

def callWith (h : Header) (args : List Arg) (f : Fn) : Option Step :=
  steps (callFn h .plain args.length f :: (args.zip f.params).map fun (a, t) => makeArg h a t)

/-- The operator functions of an expression: members of the first operand's
class and free functions, ranked operand by operand ([over.match.oper]). -/
def operators (h : Header) (name : String) (first : Class) (o : Object) (rest : List Arg) :
    List (List Ics × Fn) :=
  (first.of .method).filterMap (fun m =>
    if m.fn.name = name then (viable (some o) rest m.fn).map (·, m.fn) else none) ++
  h.free.filterMap fun f =>
    if f.name = name then
      (viable none (first.object o.lvalue :: rest) f).map fun r => (r.drop 1, f)
    else none

def callOperator (h : Header) (first : Class) (o : Object) (rest : List Arg) (f : Fn) :
    Option Step :=
  callWith h (if f.member then rest else first.object o.lvalue :: rest) f

def relational : List String := ["operator<", "operator>", "operator<=", "operator>="]

inductive Expr where
  /-- A variable of class type: made, then destroyed at the end of its scope. -/
  | var (cls : String) (form : Init) (args : List Arg)
  /-- A class derived from it does the same through the base entries. -/
  | derived (cls : String) (args : List Arg)
  | call (name : String) (args : List Arg)
  | method (cls name : String) (args : List Arg) (object : Object := {})
  | assign (cls : String) (value : Arg)
  | convert (cls : String) (to : Ty) (cast : Bool := false)
  /-- `a op b`, `op a`. -/
  | operate (name cls : String) (rest : List Arg := []) (object : Object := {})
  /-- `noexcept(T(args))`: the construction and the temporary's destruction. -/
  | noexceptOf (cls : String) (args : List Arg)
  /-- `noexcept(t.~T())`. -/
  | noexceptEnd (cls : String)
  /-- `delete new T(args)`. -/
  | heap (cls : String) (args : List Arg)
  /-- `delete[] f(args)`. -/
  | freeArray (name : String) (args : List Arg)

/-- The class's own allocation function; the global one is not this library's. -/
def allocator (h : Header) (c : Class) (name : String) : Option Step :=
  match (c.of .method).find? (·.fn.name = name) with
  | some m => callFn h .plain m.fn.params.length m.fn
  | none => some {}

def freeNamed (h : Header) (name : String) (args : List Arg) : Option Fn :=
  best (h.free.filterMap fun f =>
    if f.name = name then (viable none args f).map (·, f) else none)

/-- The conversion function to use: an implicit conversion skips explicit ones
([over.match.conv]). -/
def chooseConversion (c : Class) (to : Ty) (cast : Bool) : Option Member :=
  best (((c.of .convert).filter fun m => cast || !m.fn.isExplicit).filterMap fun m =>
    (conversion { ty := m.fn.ret } to).map fun r => ([r], m))

def eval (h : Header) : Expr → Option Step
  | .var n form args => (h.find n).bind fun c =>
    steps [init h .complete h.depth c form args, destroy h .complete h.depth c]
  | .derived n args => (h.find n).bind fun c =>
    steps [init h .base h.depth c .direct args, destroy h .base h.depth c]
  | .call n args => (freeNamed h n args).bind (callWith h args)
  | .method n f args o => (h.find n).bind fun c =>
    (bestMember (some o) args ((c.of .method).filter (·.fn.name = f))).bind fun m =>
      callWith h args m.fn
  | .assign n a => (h.find n).bind fun c => assign h h.depth c a
  | .convert n to cast => (h.find n).bind fun c =>
    (chooseConversion c to cast).bind fun m => callFn h (.cv m.fn.ret) 0 m.fn
  | .operate op n rest o => (h.find n).bind fun c =>
    match operators h op c o rest with
    -- [over.match.oper]/3.4: with no `<` declared, `a < b` is `(a <=> b) < 0`.
    | [] =>
      if h.cxx20 && op ∈ relational then
        (best (operators h "operator<=>" c o rest)).bind (callOperator h c o rest)
      else none
    | cs => (best cs).bind (callOperator h c o rest)
  | .noexceptOf n args => (h.find n).bind fun c => (c.of .dtor).head?.bind fun dtor =>
    let made := if c.fieldwise h.cxx20 .direct args then
        (h.partsOf c).foldr (fun p r => (chooseCtor p .direct []).bind fun k =>
          r.map (h.nothrow h.depth p k && ·)) (some true)
      else (chooseCtor c .direct args).filter (usable ·.fn) |>.map (h.nothrow h.depth c)
    made.bind fun quiet =>
      if usable dtor.fn then
        some { value := if quiet && h.nothrow h.depth c dtor then 1 else 0 }
      else none
  | .noexceptEnd n => (h.find n).bind fun c => (c.of .dtor).head?.bind fun dtor =>
    if usable dtor.fn then some { value := if h.nothrow h.depth c dtor then 1 else 0 } else none
  | .heap n args => (h.find n).bind fun c =>
    steps [allocator h c "operator new", init h .complete h.depth c .direct args,
      destroy h .complete h.depth c, allocator h c "operator delete"]
  | .freeArray n args => (freeNamed h n args).bind fun f => (pointee h f.ret).bind fun c =>
    steps [callWith h args f, destroy h .complete h.depth c, allocator h c "operator delete[]"]

/-! ## One edit -/

structure ClassEdit where
  cls : String
  edit : String
  old : Header
  new : Header
  uses : List Expr

def needs (h : Header) (uses : List Expr) : List Import :=
  uses.flatMap fun u => ((eval h u).map (·.imports)).getD []

def results (h : Header) (uses : List Expr) : List (Option Int) :=
  uses.map fun u => (eval h u).map (·.value)

def ClassEdit.row (e : ClassEdit) : Row :=
  { cls := e.cls, edit := e.edit
    old := oldClient (needs e.old.expanded e.uses) e.new.expanded.exports
    rebuilt := rebuilt (results e.old.expanded e.uses) (results e.new.expanded e.uses) }

/-- The old source is a valid client of the old release, and uses it. -/
def ClassEdit.wellFormed (e : ClassEdit) : Bool :=
  !e.uses.isEmpty && (results e.old.expanded e.uses).all (·.isSome) &&
    decide (oldClient (needs e.old.expanded e.uses) e.old.expanded.exports = .keeps)

end AbiLean.ApiBasis
