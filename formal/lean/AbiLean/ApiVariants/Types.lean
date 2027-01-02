import AbiLean.ApiBasis.Core
import AbiLean.Layout

/-!
# Operand types: bytes, registers, meaning and conversions

A row of the API basis edits an `int` or one small struct. Here the type is a
value a rule is quantified over. `Ty` holds the type constructors a C or C++
declaration is written with; layout (System V psABI 3.1.2), register classes
(3.2.3) and implicit conversions are functions on it, so a rule proved for
every `Ty` holds for each type the generator schedules.
-/
namespace AbiLean.ApiVariants
open AbiLean.ApiBasis (OldClient Rebuilt)

/-- What the bits of an arithmetic value are. -/
inductive Num where
  | sint (bytes : Nat) | uint (bytes : Nat) | flag | float (bytes : Nat)
  /-- The x87 80-bit format, in 16 bytes. -/
  | extended
  deriving DecidableEq, Repr

inductive Ty where
  | none
  | num (name : String) (rep : Num)
  | vector
  | enum (name : String) (rep : Num) (strong : Bool)
  | void
  | incomplete (tag : String)
  | nullp
  | ptr (to : Ty)
  | ref (to : Ty)
  | rref (to : Ty)
  | const (of : Ty)
  /-- A pointer to a function; `quiet` is `noexcept`, a part of the type. -/
  | hook (params ret : Ty) (quiet : Bool)
  | memobj (owner : String) (to : Ty)
  | memfn (owner : String) (params : Ty)
  | array (of : Ty) (count : Nat)
  /-- A class with its members in order; `over`: a union, all at offset zero. -/
  | cls (name : String) (members : Ty) (trivial over : Bool)
  /-- `template <class V> struct VPack { V item; }`. -/
  | boxed (of : Ty)
  /-- Several types in a row: parameters, or members. -/
  | cons (head tail : Ty)
  deriving DecidableEq, Repr

namespace Ty

def int : Ty := .num "int" (.sint 4)
def long : Ty := .num "long" (.sint 8)
def float : Ty := .num "float" (.float 4)
def double : Ty := .num "double" (.float 8)

/-- Without its own `const`. -/
def plain : Ty → Ty
  | .const t => t
  | t => t

/-- A parameter is never an array and has no `const` of its own ([dcl.fct]/5). -/
def param : Ty → Ty
  | .const t => t
  | .array t _ => .ptr t
  | t => t

end Ty

/-! ## Layout -/

inductive Scalar where
  | integer | sse | x87 | wide
  deriving DecidableEq, Repr

def Num.bytes : Num → Nat
  | .sint n | .uint n | .float n => n
  | .flag => 1
  | .extended => 16

def Num.scalar : Num → Scalar
  | .float _ => .sse
  | .extended => .x87
  | _ => .integer

open AbiLean.Layout (alignUp)

/-- What a type occupies from `start` on: the end, the alignment, and each
scalar with its offset and size. -/
structure Laid where
  stop : Nat
  align : Nat
  scalars : List (Nat × Nat × Scalar)

def atom (size align : Nat) (s : Scalar) (start : Nat) : Laid :=
  let o := alignUp start align
  ⟨o + size, align, [(o, size, s)]⟩

/-- A complete object of the members `inner` laid out from zero. -/
def nest (inner : Laid) (start : Nat) : Laid :=
  let o := alignUp start inner.align
  ⟨o + alignUp inner.stop inner.align, inner.align,
    inner.scalars.map fun (at', size, s) => (o + at', size, s)⟩

def Ty.lay (over : Bool) : Ty → Nat → Laid
  | .none, s | .void, s | .incomplete _, s => ⟨s, 1, []⟩
  | .num _ r, s => atom r.bytes r.bytes r.scalar s
  | .enum _ r _, s => atom r.bytes r.bytes r.scalar s
  | .vector, s => atom 16 16 .wide s
  | .nullp, s | .ptr _, s | .ref _, s | .rref _, s | .hook .., s | .memobj .., s =>
    atom 8 8 .integer s
  | .memfn .., s => nest ⟨16, 8, [(0, 8, .integer), (8, 8, .integer)]⟩ s
  | .const t, s => t.lay over s
  | .array t n, s =>
    let one := t.lay false 0
    let size := alignUp one.stop one.align
    nest ⟨size * n, one.align, (List.range n).flatMap fun k =>
      one.scalars.map fun (o, z, c) => (size * k + o, z, c)⟩ s
  | .cls _ ms _ u, s => nest (ms.lay u 0) s
  | .boxed t, s => nest (t.lay false 0) s
  | .cons h t, s =>
    let a := h.lay over s
    let b := t.lay over (if over then s else a.stop)
    ⟨max a.stop b.stop, max a.align b.align, a.scalars ++ b.scalars⟩

def Ty.laid (t : Ty) : Laid := nest (t.lay false 0) 0
def Ty.size (t : Ty) : Nat := t.laid.stop
def Ty.align (t : Ty) : Nat := t.laid.align

/-! ## How a value travels (psABI 3.2.3, Itanium C++ ABI 3.1.1) -/

inductive Cls where
  | integer | sse | x87
  deriving DecidableEq, Repr

inductive Pass where
  /-- The address of an object the caller made: a class with a copy
  constructor or a destructor of its own. -/
  | reference
  | memory (size align : Nat)
  | registers (cs : List Cls)
  deriving DecidableEq, Repr

/-- Trivial for the purposes of calls. -/
def Ty.trivial : Ty → Bool
  | .cls _ ms t _ => t && ms.trivial
  | .boxed t | .const t | .array t _ => t.trivial
  | .cons a b => a.trivial && b.trivial
  | _ => true

def eightbyte (scalars : List (Nat × Nat × Scalar)) (k : Nat) : Cls :=
  let here := scalars.filter fun (o, z, _) => o < 8 * (k + 1) && 8 * k < o + z
  if here.any fun (_, _, s) => s = .integer then .integer
  else if here.any fun (_, _, s) => s = .x87 then .x87 else .sse

def passing (trivial : Bool) (l : Laid) : Pass :=
  let size := alignUp l.stop l.align
  if !trivial then .reference
  else if size > 16 || l.scalars.any fun (o, z, _) => o % min z 16 ≠ 0 then
    .memory size l.align
  else if l.scalars.any fun (_, _, s) => s = .wide then .registers [.sse]
  else .registers ((List.range ((size + 7) / 8)).map (eightbyte l.scalars))

def Ty.pass (t : Ty) : Pass := passing t.trivial t.laid

/-! ## What the two sides of an interface must agree on -/

/-- The value without the names that are in no binary. An enum is its
underlying integer and a reference is an address. Behind the `void *` and the
opaque handles of the programs here is an `int`. -/
def Ty.meaning : Ty → Ty
  | .num _ r | .enum _ r _ => .num "" r
  | .const t => t.meaning
  | .ptr t | .ref t | .rref t => .ptr t.meaning
  | .void | .incomplete _ => .num "" (.sint 4)
  | .hook ps r _ => .hook ps.meaning r.meaning false
  | .memobj _ t => .memobj "" t.meaning
  | .memfn _ ps => .memfn "" ps.meaning
  | .array t n => .array t.meaning n
  | .cls _ ms t u => .cls "" ms.meaning t u
  | .boxed t => .cls "" (.cons t.meaning .none) t.trivial false
  | .cons a b => .cons a.meaning b.meaning
  | t => t

/-- The type says less than the programs know: a `void *` or a pointer to an
incomplete type tells nobody what lies behind it. -/
def Ty.unspecified : Ty → Bool
  | .void | .incomplete _ => true
  | .ptr t | .ref t | .rref t | .const t | .memobj _ t | .array t _ | .boxed t => t.unspecified
  | .hook ps r _ => ps.unspecified || r.unspecified
  | .memfn _ ps => ps.unspecified
  | .cls _ ms _ _ => ms.unspecified
  | .cons a b => a.unspecified || b.unspecified
  | _ => false

/-- What another client may see of an edit from `a` to `b` whose contract holds
for the clients here. One that kept something else behind the pointer breaks,
and one that takes the address of the declaration, or deduces its type, names
another type now. -/
def elsewhere (a b : Ty) : String :=
  if a = b then "accepts"
  else if a.unspecified || b.unspecified then "breaks" else "rejects"

def Num.integral : Num → Bool
  | .sint _ | .uint _ | .flag => true
  | _ => false

/-- Two meanings of the same place that a run on this platform need not tell
apart. A small integer has the same low bytes at every width; a `nullptr_t` is
never read; a function called through another type finds what the registers
happen to hold. The contract is broken all the same. -/
def loose : Ty → Ty → Bool
  | .num _ r, .num _ s => r = s || (r.integral && s.integral)
  | .ptr a, .ptr b => loose a b
  | .hook .., .hook .. | .memfn .., .memfn .. => true
  | .nullp, _ | _, .nullp => true
  | .array a n, .array b m => a = .nullp || (n = m && loose a b)
  | .cons a b, .cons c d => loose a c && loose b d
  -- One class is the beginning of the other.
  | .cons .., .none | .none, .cons .. => true
  -- A union holds its first member here.
  | .cls _ (.cons a _) _ true, .cls _ (.cons b _) .. => loose a b
  | .cls _ (.cons a _) .., .cls _ (.cons b _) _ true => loose a b
  | .cls _ a .., .cls _ b .. => loose a b
  -- An SSE register holds four floats of a vector or two of a class.
  | .vector, .cls _ (.cons (.num _ (.float 4)) _) ..
  | .cls _ (.cons (.num _ (.float 4)) _) .., .vector => true
  -- A class read where a pointer lies goes on into what the library keeps
  -- behind the pointer.
  | .cls .., .ptr _ | .ptr _, .cls .. => true
  | a, b => a = b

/-! ## Implicit conversion of a value or an object -/

def Ty.arithmetic : Ty → Bool
  | .num .. | .enum _ _ false => true
  | _ => false

/-- The type an expression of declared type `t` has. -/
def Ty.value : Ty → Ty
  | .ref t | .rref t => t.plain
  | t => t.plain

/-- C23 [enumeration specifiers], [compatible type]. The scheduled fixed
    C enumeration with a one-byte unsigned representation has the declared
    compatible type unsigned char. This is not general integer promotion. -/
def byteEnumPair (a b : Ty) : Bool :=
  let isByte := fun t => t == Ty.num "uchar" (.uint 1)
  let isEnum := fun t => match t with
    | Ty.enum _ (.uint 1) false => true
    | _ => false
  (isEnum a && isByte b) || (isEnum b && isByte a)

/-- A single argument in a placed type or in the parameter list of a hook. -/
def byteCallbackParams : Ty → Ty → Bool
  | .cons a .none, .cons b .none => byteEnumPair a b
  | a, b => byteEnumPair a b

/-- Initializing `dst` with a value of type `src`: ill-formed, or whether the
value survives. Every number here is in the range of both types. -/
def init (cxx : Bool) (src dst : Ty) : Option Bool :=
  if src = dst then some true
  else match src, dst with
    | .num .., .num .. => some true
    | .enum _ _ false, .num .. => some true
    | .num .., .enum _ _ false => if cxx then none else some true
    | .enum _ _ false, .enum _ _ false => if cxx then none else some true
    | .nullp, .ptr _ => some false
    | .array a n, .array b m => if n = m then init cxx a b else none
    -- An array decays; const may be added to what a pointer points to.
    | .array a _, .ptr b => if b = a || b = .const a then some true else none
    | .ptr a, .ptr b =>
      if b = .const a then some true
      else if b = .void && a = a.plain then some true
      else if a = .void && !cxx then some true
      else none
    | .hook a r false, .hook b s false =>
      if !cxx && r = s && byteCallbackParams a b then some true else none
    | .hook a r true, .hook b s false => if a = b && r = s then some true else none
    | _, _ => none

/-- Initializing a declared `dst` with an expression declared as `src`. A
client passes an rvalue to a `T &&` with `static_cast`. -/
def convert (cxx : Bool) (src dst : Ty) : Option Bool :=
  let v := src.value
  match dst.plain with
  -- There is no temporary of array type to bind to.
  | .ref (.const (.array t n)) => if v = .array t n then some true else none
  | .ref (.const t) => init cxx v t
  | .ref t =>
    let kept := match src with
      | .ref s | .rref s => s
      | s => s
    if kept = t then some true else none
  | .rref t => init cxx v t
  | t => init cxx v t

/-- Reading a value a release now keeps as `src` into a variable of the old type
`dst`: a `bool` kept only that the number was not zero. -/
def readBack (cxx : Bool) (src dst : Ty) : Option Bool :=
  (convert cxx src dst).map fun same =>
    same && !(isFlag src.value.meaning && !isFlag dst.value.meaning)
where
  isFlag : Ty → Bool
    | .num _ .flag => true
    | _ => false

theorem fixed_byte_callback (name : String) (cxx : Bool) (r : Ty) :
    let a := Ty.hook (.enum name (.uint 1) false) r false
    let b := Ty.hook (.num "uchar" (.uint 1)) r false
    a.meaning = b.meaning ∧
      init cxx a b = (if cxx then none else some true) ∧
      init cxx b a = (if cxx then none else some true) := by
  cases cxx <;> simp [Ty.meaning, init, byteCallbackParams, byteEnumPair]

theorem same_type_converts (cxx : Bool) (t : Ty) : init cxx t t = some true := by
  unfold init; simp

/-- **Names are not in a value.** A type and the same type under another name
or const have one meaning, so an edit between them breaks no contract. -/
theorem const_keeps_meaning (t : Ty) : (Ty.const t).meaning = t.meaning := rfl
theorem reference_is_pointer (t : Ty) : (Ty.ref t).meaning = (Ty.ptr t).meaning := rfl
theorem enum_is_integer (n m : String) (r : Num) (s : Bool) :
    (Ty.enum n r s).meaning = (Ty.num m r).meaning := rfl

/-- **A constant pointee changes no register**, for every operand type. -/
theorem pointee_const_keeps_passing (t : Ty) :
    (Ty.ptr (.const t)).pass = (Ty.ptr t).pass := by
  simp [Ty.pass, Ty.trivial, Ty.laid, Ty.lay]

/-- A pointer or a reference to any type travels in one integer register. -/
theorem address_in_register (t : Ty) :
    (Ty.ptr t).pass = .registers [.integer] ∧ (Ty.ref t).pass = .registers [.integer] ∧
      (Ty.rref t).pass = .registers [.integer] := by
  have h : passing true (nest (atom 8 8 .integer 0) 0) = .registers [.integer] := by decide
  refine ⟨?_, ?_, ?_⟩ <;> simpa [Ty.pass, Ty.trivial, Ty.laid, Ty.lay] using h

/-- **A class with special members of its own travels by address**, whatever
its members are. -/
theorem nontrivial_by_reference (n : String) (ms : Ty) (u : Bool) :
    (Ty.cls n ms false u).pass = .reference := by
  simp [Ty.pass, passing, Ty.trivial]

/-! ## The types of the schedule, by name -/

def has : Ty := .cons .int (.cons .int .none)

def named : String → Option Ty
  | "schar" => some (.num "schar" (.sint 1))
  | "char" => some (.num "char" (.sint 1))
  | "uchar" => some (.num "uchar" (.uint 1))
  | "short" => some (.num "short" (.sint 2))
  | "ushort" => some (.num "ushort" (.uint 2))
  | "int" => some .int
  | "uint" => some (.num "uint" (.uint 4))
  | "long" => some .long
  | "ulong" => some (.num "ulong" (.uint 8))
  | "llong" => some (.num "llong" (.sint 8))
  | "ullong" => some (.num "ullong" (.uint 8))
  | "bool" => some (.num "bool" .flag)
  | "wchar" => some (.num "wchar" (.sint 4))
  | "char8" => some (.num "char8" (.uint 1))
  | "char16" => some (.num "char16" (.uint 2))
  | "char32" => some (.num "char32" (.uint 4))
  | "float" => some .float
  | "double" => some .double
  | "ldouble" => some (.num "ldouble" .extended)
  | "int128" => some (.num "int128" (.sint 16))
  | "uint128" => some (.num "uint128" (.uint 16))
  | "vector" => some .vector
  -- No enumerator is negative, so gcc and clang pick `unsigned int`.
  | "enum" => some (.enum "VColor" (.uint 4) false)
  | "enum_fixed" => some (.enum "VTiny" (.uint 1) false)
  | "enum_class" => some (.enum "VMode" (.sint 4) true)
  | "ptr" => some (.ptr .int)
  | "ptr_const" => some (.ptr (.const .int))
  | "ptr_void" => some (.ptr .void)
  | "handle" => some (.ptr (.incomplete "VNode"))
  | "handle_other" => some (.ptr (.incomplete "VOther"))
  | "ref" => some (.ref .int)
  | "ref_const" => some (.ref (.const .int))
  | "rref" => some (.rref .int)
  | "fnptr" => some (.hook .int .int false)
  | "memobj" => some (.memobj "VHas" .int)
  | "memfn" => some (.memfn "VHas" .int)
  | "nullptr" => some .nullp
  | "array" => some (.array .int 2)
  | "small" => some (.cls "VSmall" (.cons .int (.cons .int .none)) true false)
  | "point" => some (.cls "VPoint" (.cons .float (.cons .float .none)) true false)
  | "big" => some (.cls "VBig" (.array .long 3) true false)
  | "union" => some (.cls "VEither" (.cons .int (.cons .float .none)) true true)
  | "nontrivial" => some (.cls "VOwner" (.cons .int .none) false false)
  | "instance" => some (.boxed .int)
  | "ptr_long" => some (.ptr .long)
  | "ptr_const_long" => some (.ptr (.const .long))
  | "ref_long" => some (.ref .long)
  | "ref_const_long" => some (.ref (.const .long))
  | "rref_long" => some (.rref .long)
  | "fnptr_double" => some (.hook .double .int false)
  | "memobj_long" => some (.memobj "VWide" .long)
  | "memfn_double" => some (.memfn "VHas" .double)
  | "array_long" => some (.array .long 2)
  | "instance_long" => some (.boxed .long)
  | _ => none

/-- In C three names are typedefs of an integer type (C11 7.19 and 7.28); in C++
each is a type of its own ([basic.fundamental]). -/
def namedIn (cxx : Bool) (name : String) : Option Ty :=
  if cxx then named name
  else match name with
    | "wchar" => named "int"
    | "char16" => named "ushort"
    | "char32" => named "uint"
    | _ => named name

/-- The type a position builds from the operand. -/
def place (position : String) (t : Ty) : Option Ty :=
  match position with
  | "plain" | "-" => some t
  | "pointee" => some (.ptr t)
  | "referent" => some (.ref (.const t))
  | "template_argument" => some (.boxed t)
  | "callback_parameter" => some (.hook t.param .int false)
  | _ => none

/-! ## Rows -/

/-- What one scheduled instance does. -/
structure Outcome where
  old : OldClient
  /-- Whether a run must show the break, or may hide it (`loose`). -/
  shown : Bool := true
  rebuilt : Rebuilt
  /-- The worst any client of the edited declaration sees: `breaks` or
  `rejects` when the client here uses less than the edit touches. -/
  others : String := "accepts"

structure Case where
  cls : String
  type : String
  newType : String
  position : String
  context : String
  spelling : String
  std : String

def Case.cxx (c : Case) : Bool := c.std.startsWith "c++"
def Case.construct (c : Case) : String := (c.cls.splitOn "/").headD ""
def Case.edit (c : Case) : String := (c.cls.splitOn "/").getD 1 ""
/-- The symbol is the plain name. -/
def Case.cLinkage (c : Case) : Bool := !c.cxx || c.context = "extern_c"

end AbiLean.ApiVariants
