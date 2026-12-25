import AbiLean.ApiBasis.Class
import AbiLean.ApiBasis.Layout.Record

/-!
# One release of declarations written with each other

A record holds an enum, a typedef, a macro-sized array, a record, a union, a
callback and a template; functions, methods, constructors and virtual functions
take it by value. What a compiler reads from the header (`Step.value`) and what a
built client holds of it (`Step.holds`) is computed from the declarations, so any
edits of them can be made together (`Pairs.Edits`).

A mangled name, a call and an overload choice are those of `Function` and
`Class`, a member's place that of `Layout.Record`.
-/
namespace AbiLean.ApiBasis.Pairs
open AbiLean.Layout (alignUp)

/-! ## Declarations -/

/-- A default argument, or a bound: a number, or a macro and what is added. -/
inductive Num where
  | lit (v : Int)
  | mac (name : String) (plus : Int := 0)
  deriving DecidableEq, Repr

structure Param where
  name : String
  ty : Ty
  default : Option Num := none
  /-- What it adds to the result for each unit; 0 when the library ignores it. -/
  weight : Int := 0
  deriving DecidableEq, Repr

/-- `Fn` with its parameters written out. `id` names it across a rename. -/
structure Func where
  id : String
  fn : Fn
  params : List Param := []
  /-- A slot of the vtable of its class. -/
  isVirtual : Bool := false
  pure : Bool := false
  deriving DecidableEq, Repr

structure Field where
  name : String
  ty : Ty
  bound : Option Num := none
  bits : Option Nat := none
  access : Access := .pub
  isConst : Bool := false
  align : Nat := 0
  /-- Its default member initializer. -/
  initial : Option Int := none
  /-- What the library keeps there; an edit adds members it does not use. -/
  means : String := name
  deriving DecidableEq, Repr

structure Rec where
  name : String
  fields : List Field
  bases : List (String × Access) := []
  union : Bool := false
  packed : Bool := false
  align : Nat := 0
  visible : Bool := true
  ctor : Bool := false
  dtor : Bool := false
  deriving DecidableEq, Repr

structure En where
  name : String
  /-- An enumerator without a value is one more than the one before it. -/
  items : List (String × Option Int)
  bytes : Nat := 4
  isScoped : Bool := false
  deriving DecidableEq, Repr

structure Obj where
  name : String
  ty : Ty
  count : Nat := 1
  isConst : Bool := false
  access : Access := .pub
  /-- The value the header gives it. -/
  constant : Option Int := none
  deriving DecidableEq, Repr

/-- An object-like macro, or `x * times + plus` of its one parameter. -/
inductive Macro where
  | object (value : Int) (unsigned : Bool := false)
  | call (arity : Nat) (times plus : Int)
  deriving DecidableEq, Repr

/-- `template <class T, int N = arg> struct PcBox`, its partial specialization
for pointers, and the alias `PcBox<T, wide>`. -/
structure Box where
  /-- A member in front of `v`, and one behind it. -/
  extra : Bool := false
  more : Bool := false
  first : Bool := true
  arg : Int := 2
  /-- What `width()` adds to its argument. -/
  plus : Int := 0
  pointers : Bool := true
  wide : Int := 3
  deriving DecidableEq, Repr

structure Release where
  macros : List (String × Macro)
  /-- Object-like macros defined after the declarations, for a name used in the
  client's source: `#define old new`. -/
  renames : List (String × String) := []
  enums : List En
  typedefs : List (String × Ty)
  records : List Rec
  funcs : List Func
  objects : List Obj
  /-- Types and templates of which only the presence counts, and the names a
  using-declaration, a using-directive or an alias brings. -/
  names : List String
  box : Box := {}
  /-- Classes no client may derive from. -/
  final : List String := []
  deriving DecidableEq, Repr

namespace Release
variable (r : Release)

/-! ## Types -/

/-- A typedef may name another. -/
def expand (t : Ty) : Ty := (t.expand r.typedefs).expand r.typedefs

def record (n : String) : Option Rec := r.records.find? (·.name = n)
def enum (n : String) : Option En := r.enums.find? (·.name = n)
def object (n : String) : Option Obj := r.objects.find? (·.name = n)
def func (id : String) : Option Func := r.funcs.find? (·.id = id)

def number (n : Num) : Option Int :=
  match n with
  | .lit v => some v
  | .mac m p => match r.macros.lookup m with
    | some (.object v _) => some (v + p)
    | _ => none

/-- How the bits of a scalar are read. A signed and an unsigned integer agree on
the values the library keeps. -/
inductive Scalar where
  | integer | floating | pointer
  deriving DecidableEq, Repr

def builtin : String → Option (Nat × Scalar)
  | "short" | "unsigned short" => some (2, .integer)
  | "unsigned" => some (4, .integer)
  | "float" => some (4, .floating)
  | _ => none

/-! ## Layout -/

structure Place where
  path : List String
  bit : Nat
  width : Nat
  scalar : Scalar
  deriving DecidableEq, Repr

structure Shape where
  size : Nat
  align : Nat
  places : List Place
  deriving DecidableEq, Repr

def Shape.scalar (size : Nat) (s : Scalar) : Shape :=
  ⟨size, size, [⟨[], 0, 8 * size, s⟩]⟩

/-- `Record.Decl` places the members of one record; what is inside a member
moves with it. An anonymous member's own members are members of the record. -/
def layRec (shapeOf : Ty → Shape) (rec : Rec) (bound : Num → Int) : Shape :=
  let parts : List (Record.Member × Shape × List String) :=
    (rec.bases.map fun b =>
      let s := shapeOf (.named b.1)
      ({ name := b.1, rep := .record b.1, size := s.size, align := s.align }, s, [])) ++
    rec.fields.map fun f =>
      let s := shapeOf f.ty
      let count := (f.bound.map fun n => (bound n).toNat).getD 1
      ({ name := f.name, rep := .record "", size := s.size,
         align := max s.align f.align, count, bits := f.bits }, s,
        if f.means = "" then [] else [f.means])
  let d : Record.Decl :=
    { members := parts.map (·.1), key := if rec.union then .union else .struct,
      packed := rec.packed, alignas := max 1 rec.align }
  { size := d.size, align := d.align
    places := (parts.zip (d.places.map (·.2))).flatMap fun ((m, s, path), at') =>
      match m.bits, s.places with
      | some w, p :: _ => [⟨path, at', w, p.scalar⟩]
      | _, ps => ps.map fun p => { p with path := path ++ p.path, bit := at' + p.bit } }

def shape (r : Release) : Nat → Ty → Shape
  | 0, _ => ⟨0, 1, []⟩
  | n + 1, t =>
    match r.expand t with
    | .bool | .char => .scalar 1 .integer
    | .int => .scalar 4 .integer
    | .long => .scalar 8 .integer
    | .double => .scalar 8 .floating
    | .const t => r.shape n t
    | .void => ⟨0, 1, []⟩
    | .ptr _ | .ref _ | .rref _ => .scalar 8 .pointer
    | .named "PcBox<int>" =>
      layRec (r.shape n)
        { name := "PcBox<int>",
          fields := (if r.box.extra then [{ name := "fresh_box", ty := .int }] else []) ++
            { name := "v", ty := .int } ::
            (if r.box.more then [{ name := "fresh_more", ty := .int }] else []) } fun _ => 1
    | .named x =>
      match builtin x, r.enum x, r.record x with
      | some (s, k), _, _ => .scalar s k
      | _, some e, _ => .scalar e.bytes .integer
      | _, _, some rec => layRec (r.shape n) rec fun b => (r.number b).getD 1
      | _, _, _ => ⟨0, 1, []⟩

/-- Members nest no deeper than this. -/
def depth : Nat := 6

/-! ## Functions as `Function` and `Class` read them -/

/-- An argument's own type may be spelled through a typedef too. -/
def argument (a : Arg) : Arg := { a with ty := r.expand a.ty }

def defaults (ps : List Param) : List Int :=
  ps.filterMap fun p => p.default.bind fun d => (r.number d).map (p.weight * ·)

/-- A type the declaration spells through a typedef is its target. -/
def toFn (f : Func) : Fn :=
  { f.fn with
    params := f.params.map fun p => r.expand p.ty
    paramNames := f.params.map (·.name)
    ret := r.expand f.fn.ret
    defaults := r.defaults f.params }

/-- A class or an enum passed by value: what its name stands for is not in the
symbol. -/
def byValue (f : Fn) : List String :=
  f.params.filterMap fun t => match t.param with
    | .named n => some n
    | _ => none

end Release

/-! ## What a built client holds -/

inductive Key where
  /-- An imported function; constructors and destructors under their name. -/
  | function (s : Sym)
  /-- Size and alignment of a type the client makes. -/
  | extent (type : String)
  | place (type : String) (path : List String)
  /-- By address when it is not trivial for calls. -/
  | trivial (type : String)
  | object (name : String)
  /-- The client stores to it. -/
  | writable (name : String)
  /-- What a call through slot `i` of the class runs, and that something does. -/
  | slot (cls : String) (i : Nat)
  | defined (cls : String) (i : Nat)
  /-- A table the client copies or continues is as long as it was. -/
  | slots (cls : String)
  deriving DecidableEq, Repr

inductive Answer where
  | contract (c : Contract)
  | numbers (ns : List Nat)
  | place (bit width : Nat) (s : Release.Scalar)
  | sym (s : Sym) (c : Contract)
  | yes (b : Bool)
  deriving DecidableEq, Repr

namespace Release
variable (r : Release)

def virtuals (cls : String) : List Func :=
  r.funcs.filter fun f => f.fn.scope = [cls] && f.isVirtual && f.fn.isExplicit = false

/-- The symbol without its class: an overrider has the same slot. -/
def unscoped (f : Func) : Sym := { (r.toFn f).sym with scope := [] }

def specials : List String := ["PcObj", "PcGuard"]

/-- Itanium 3.1.1 for the classes of the release: a user-provided copy or move
constructor or destructor that is not deleted. -/
def isTrivial (n : String) : Bool :=
  let own := r.funcs.any fun f =>
    f.fn.scope = [n] && f.fn.placement ≠ .deleted &&
      (f.fn.name = "~" ++ n || f.fn.name = n && f.params.map (·.ty) ∈
        [[.ref (.const (.named n))], [.rref (.named n)]])
  let rec' := (r.record n).any (·.dtor)
  !(own || rec')

/-- The library's answer; `shapeOf` is its layout of a named type. -/
def answers (r : Release) (shapeOf : String → Shape) : Key → Option Answer
  | .function s =>
    (r.funcs.find? fun f =>
      f.fn.placement = .library && !f.pure && (r.toFn f).sym = s).map fun f =>
        .contract (r.toFn f).contract
  | .extent t => let s := shapeOf t; some (.numbers [s.size, s.align])
  | .place t p => ((shapeOf t).places.find? (·.path = p)).map fun q =>
      .place q.bit q.width q.scalar
  | .trivial t => some (.yes (r.isTrivial t))
  | .object n => (r.object n).map fun o =>
      let s := r.shape depth o.ty
      .numbers [s.size * o.count, (s.places.map fun p => if p.scalar = .floating then 1 else 0).sum]
  | .writable n => (r.object n).map fun o => .yes (!o.isConst)
  | .slot c i => ((r.virtuals c)[i]?).map fun f => .sym (r.unscoped f) (r.toFn f).contract
  | .defined c i => ((r.virtuals c)[i]?).map fun f => .yes (!f.pure)
  | .slots c => some (.numbers [(r.virtuals c).length])

def provides (r : Release) : Key → Option Answer :=
  r.answers fun t => r.shape depth (.named t)

end Release

/-! ## The client -/

/-- What one line of the client prints, and what its compiled code holds. Only
the old client is asked for the second. -/
structure Step where
  value : Int := 0
  holds : Unit → List Key := fun _ => []

abbrev Line := Release → Option Step

def Step.and (a b : Step) : Step := ⟨a.value + b.value, fun _ => a.holds () ++ b.holds ()⟩

/-- Lines the client writes one after another. -/
def both (xs : List Line) : Line := fun r =>
  xs.foldr (fun x acc => (x r).bind fun a => acc.map a.and) (some {})

def says (v : Release → Option Int) : Line := fun r => (v r).map fun v => { value := v }
def needs (c : Release → Bool) : Line := fun r => if c r then some {} else none

/-- The client's identifier after the macros that rename one. -/
def Release.spelled (r : Release) (n : String) : String := (r.renames.lookup n).getD n

/-- The whole record is passed, filled or summed: each member the library uses.
It keeps nothing in the anonymous union, whose members have no `means`. -/
def Release.whole (r : Release) (t : String) : List Key :=
  .extent t :: .trivial t :: ((r.shape Release.depth (.named t)).places.map fun p => .place t p.path)

/-- `unsigned` and `float` are numbers: they convert as one, and are no match of
an `int`. -/
def ranked (t : Ty) : Ty :=
  match t with
  | .named "unsigned" | .named "float" | .named "short" => .long
  | t => t

def calls (candidates : Release → List Fn) (args : List Arg) (o : Option Object := none)
    (to : Ty := .int) (constant : Bool := false) : Line := fun r =>
  let args := args.map r.argument
  let best := (candidates r).filterMap fun f => (viable o args { f with params := f.params.map ranked }).map (·, f)
  (unique better best).bind fun (_, f) =>
    if usable f && convertible f.ret to && (!constant || f.isConstexpr) then
      some { value := f.value + defaulted f args.length
             holds := fun _ => if f.placement = .library then
                 .function f.sym :: (Release.byValue f).flatMap fun t =>
                   if (r.record t).isSome then r.whole t
                   else if (r.enum t).isSome then [.extent t] else []
               else [] }
    else none

def Release.named (r : Release) (scope : List String) (n : String) : List Fn :=
  (r.funcs.filter fun f => f.fn.scope = scope && f.fn.name = r.spelled n).map r.toFn

/-- A free function, in the namespace an unqualified name finds: an inline
namespace's members are found from outside. -/
def free (n : String) (args : List Arg) (constant := false) : Line :=
  calls (fun r => (r.funcs.filter fun f =>
    f.fn.name = r.spelled n && !f.fn.member && f.fn.scope ∉ [["PcObj"], ["pcn"]]).map r.toFn)
    args (constant := constant)

def method (c n : String) (args : List Arg) (o : Object := {}) : Line :=
  calls (·.named [c] n) args (some o)

/-- A constructor call; `copy` is `T x = arg`, which no explicit one serves. -/
def construct (c : String) (args : List Arg) (copy := false) : Line :=
  calls (fun r => (r.named [c] c).filter fun f => !(copy && f.isExplicit)) args (some {}) .void

/-- The members a program reads through `r.a.b`, or stores to. -/
def Release.find (r : Release) (fuel : Nat) (t : String) (path : List String) :
    Option Field :=
  match fuel, path with
  | 0, _ | _, [] => none
  | n + 1, p :: rest =>
    match r.record t with
    | none => none
    | some rec =>
      if !rec.visible then none else
      let own := rec.fields.find? fun f => f.name = r.spelled p
      -- A member of an anonymous member, or of a public base.
      let inner := (rec.fields.filter (·.name = "")).findSome? fun f =>
        match f.ty with | .named u => r.find n u [p] | _ => none
      let based := (rec.bases.filter (·.2 = .pub)).findSome? fun b => r.find n b.1 [p]
      match (own.filter (·.access = .pub)) <|> (if own.isSome then none else inner <|> based) with
      | none => none
      | some f => if rest.isEmpty then some f else
        match r.expand f.ty with | .named u => r.find n u rest | _ => none

/-- `spelled` is what the source writes, `at` where the library keeps it. -/
def reads (t : String) (spelled : List String) (at' : List String := spelled)
    (store := false) : Line := fun r =>
  (r.find 4 t spelled).bind fun f =>
    if store && f.isConst then none
    else some { holds := fun _ => [.place t at'] }

def Release.items (e : En) : List (String × Int) :=
  (e.items.foldl (fun (acc : List (String × Int) × Int) (n, v) =>
    let v := v.getD (acc.2 + 1)
    (acc.1 ++ [(n, v)], v)) ([], -1)).1

def Release.enumerator (r : Release) (e n : String) : Option Int :=
  (r.enum e).bind fun e => (Release.items e).lookup n

end AbiLean.ApiBasis.Pairs
