import AbiLean.ApiBasis.Core

/-!
# Header text a client compiles in, and objects it reads

A client's source is a list of uses. Compiling one use

* expands the macros of the header (C11 6.10.3),
* folds the constants the header gives a value (enumerators, in-class static
  constants) and the inline bodies it defines,
* leaves what is left to the library: a call of an exported function, or a
  read or store of an exported object.

`compile` returns both the result of the use and the imports it leaves. The old
client is judged by those imports alone; the rebuilt one by the results.
-/
namespace AbiLean.ApiBasis.HeaderText

/-- A value of a client expression. `dbl` counts hundredths. -/
inductive Value where
  | int (v : Int)
  | unsigned (v : Nat)
  | dbl (hundredths : Int)
  | str (s : String)
  deriving DecidableEq, Repr

inductive Op where
  | add | mul | shl | less | atLeast
  deriving DecidableEq, Repr

inductive Expr where
  | lit (v : Value)
  /-- An identifier with no argument list behind it. -/
  | name (x : String)
  /-- An identifier with one: a call, or an invocation of a macro. -/
  | call (f : String) (args : List Expr)
  | op (o : Op) (l r : Expr)
  /-- A local variable of an inline body: `auto x = e; return body;`. -/
  | local (x : String) (e body : Expr)
  /-- A replacement list with no parentheses around it. Behind an operator of
  the client its own operators bind by precedence. -/
  | bare (e : Expr)

/-! ## The preprocessor -/

structure Macro where
  name : String
  /-- `none` for an object-like macro, the parameter names otherwise. -/
  params : Option (List String) := none
  body : Expr

abbrev Env := List (String × Expr)

def Env.get (env : Env) (x : String) : Option Expr :=
  (env.find? fun e => e.1 = x).map (·.2)

/-- Replace names by expressions; a `local` shadows. The first argument bounds
the depth of the expression. -/
def subst : Nat → Env → Expr → Expr
  | 0, _, e => e
  | n + 1, env, e => match e with
    | .lit v => .lit v
    | .name x => (env.get x).getD (.name x)
    | .call f args => .call f (args.map (subst n env))
    | .op o l r => .op o (subst n env l) (subst n env r)
    | .local x v b =>
      .local x (subst n env v) (subst n (env.filter fun e => e.1 ≠ x) b)
    | .bare b => .bare (subst n env b)

/-- C11 6.5.5 to 6.5.8: the larger binds tighter. -/
def Op.binds : Op → Nat
  | .mul => 4
  | .add => 3
  | .shl => 2
  | .less | .atLeast => 1

/-- `l o r` where `r` may be written without parentheses. -/
def joinRight (o : Op) (l r : Expr) : Expr :=
  match r with
  | .bare (.op p a b) => if p.binds ≤ o.binds then .op p (.op o l a) b else .op o l r
  | _ => .op o l r

/-- 6.10.3p9 replaces tokens: `8 + 4` before `* 2` is `8 + (4 * 2)`. -/
def join (o : Op) (l r : Expr) : Expr :=
  match l with
  | .bare (.op p a b) =>
    if p.binds < o.binds then .op p a (joinRight o b r) else joinRight o l r
  | _ => joinRight o l r

/-- All results, or `none` when one is missing. -/
def every {α : Type} : List (Option α) → Option (List α)
  | [] => some []
  | none :: _ => none
  | some a :: rest => (every rest).map (a :: ·)

def macroNamed (ms : List Macro) (hidden : List String) (x : String) : Option Macro :=
  if x ∈ hidden then none else ms.find? fun m => m.name = x

/-- C11 6.10.3: replace every macro, or `none` when an invocation is ill-formed.
`hidden` holds the macros being replaced, which are not replaced again
(6.10.3.4p2). -/
def expand (ms : List Macro) : Nat → List String → Expr → Option Expr
  | 0, _, _ => none
  | n + 1, hidden, e => match e with
    | .lit v => some (.lit v)
    | .op o l r => do some (join o (← expand ms n hidden l) (← expand ms n hidden r))
    | .local x v b =>
      do some (.local x (← expand ms n hidden v) (← expand ms n hidden b))
    | .bare b => do some (.bare (← expand ms n hidden b))
    | .name x => match macroNamed ms hidden x with
      -- 6.10.3p10: a function-like macro's name alone is not an invocation.
      | some { params := none, body, .. } => expand ms n (x :: hidden) body
      | _ => some (.name x)
    | .call f args => do
      let args ← every (args.map (expand ms n hidden))
      match macroNamed ms hidden f with
      | none => some (.call f args)
      | some { params := some ps, body, .. } =>
        -- 6.10.3p4: as many arguments as parameters.
        if ps.length = args.length then
          expand ms n (f :: hidden) (subst n (ps.zip args) body)
        else none
      | some { params := none, body, .. } =>
        -- The argument list stays behind the expansion: it must be a name.
        match body with
        | .name g => some (.call g args)
        | _ => none

/-! ## Declarations and the library -/

inductive ObjTy where
  | int | unsigned | float | long | double | text | ints
  deriving DecidableEq, Repr

/-- A name the header gives a value: an enumerator or an in-class constant. -/
structure Constant where
  name : String
  value : Value
  isPublic : Bool := true

/-- A function the header defines. -/
structure Inline where
  name : String
  params : List String
  body : Expr
  isConstexpr : Bool := false

/-- A function the library defines, and what it returns. -/
structure Function where
  name : String
  arity : Nat
  returns : List Value → Int

structure Object where
  name : String
  ty : ObjTy := .int
  bytes : Nat := 4
  isConst : Bool := false
  threadLocal : Bool := false
  version : String := "V1"
  /-- Which storage the name stands for: aliases share it. -/
  storage : String := name
  isPublic : Bool := true
  exported : Bool := true
  align : Nat := 4
  /-- Facts no compiled access records. -/
  weak : Bool := false
  initial : Int := 0

structure Release where
  macros : List Macro := []
  constants : List Constant := []
  inlines : List Inline := []
  functions : List Function := []
  objects : List Object := []

inductive Action where
  | call | read | store
  /-- A copy relocation: the client holds the object itself, in storage it
  reserved at this alignment, and the library uses it there. -/
  | copy (align : Nat)
  deriving DecidableEq, Repr

/-- What the dynamic linker looks up, and what the client does with it. -/
structure Import where
  name : String
  version : String
  action : Action
  deriving DecidableEq, Repr

/-- What compiled code assumes of the definition and the symbol does not say. -/
inductive Contract where
  | function (arity : Nat)
  | object (ty : ObjTy) (bytes : Nat) (threadLocal : Bool) (sharedWith : List String)
  deriving DecidableEq, Repr

def Release.sharing (r : Release) (o : Object) : List String :=
  (r.objects.filter fun p => p.storage = o.storage && p.name ≠ o.name).map (·.name)

def Release.contract (r : Release) (o : Object) : Contract :=
  .object o.ty o.bytes o.threadLocal (r.sharing o)

def alignments : List Nat := (List.range 13).map (2 ^ ·)

/-- A constant object is in read-only storage: it offers no store. The library
can use a copy whose storage is aligned at least as its own definition. -/
def Release.objectExports (r : Release) (o : Object) : Library Import Contract :=
  if o.exported then
    (⟨o.name, o.version, .read⟩, r.contract o) ::
      ((alignments.filter (o.align ≤ ·)).map fun a =>
        (⟨o.name, o.version, .copy a⟩, r.contract o)) ++
      if o.isConst then [] else [(⟨o.name, o.version, .store⟩, r.contract o)]
  else []

def Release.exports (r : Release) : Library Import Contract :=
  (r.functions.map fun f => (⟨f.name, "V1", .call⟩, .function f.arity)) ++
    r.objects.flatMap r.objectExports

/-! ## Compiling a use -/

/-- The value of a use. An object's value is the library's to change, so a read
gives `stored`, or the value the client itself put there. -/
inductive Result where
  | value (v : Value)
  | stored
  deriving DecidableEq, Repr

def wrap (v : Int) : Nat := (v % 4294967296).toNat

def test (b : Bool) : Value := .int (if b then 1 else 0)

/-- Both operands signed. -/
def Op.signed : Op → Int → Int → Value
  | .add, a, b => .int (a + b)
  | .mul, a, b => .int (a * b)
  | .shl, a, b => .int (a * 2 ^ b.toNat)
  | .less, a, b => test (a < b)
  | .atLeast, a, b => test (b ≤ a)

/-- 6.3.1.8: one unsigned operand makes both unsigned. -/
def Op.wrapped : Op → Nat → Nat → Value
  | .add, a, b => .unsigned (wrap (a + b))
  | .mul, a, b => .unsigned (wrap (a * b))
  | .shl, a, b => .unsigned (wrap (a * 2 ^ b))
  | .less, a, b => test (a < b)
  | .atLeast, a, b => test (b ≤ a)

def Op.apply (o : Op) : Value → Value → Option Value
  | .int a, .int b => some (o.signed a b)
  | .unsigned a, .unsigned b => some (o.wrapped a b)
  | .int a, .unsigned b => some (o.wrapped (wrap a) b)
  | .unsigned a, .int b => some (o.wrapped a (wrap b))
  | _, _ => none

/-- Compile an expression whose macros are expanded. `constant` asks for a
constant expression, as an array bound does. -/
def compile (r : Release) (constant : Bool) : Nat → Expr → Option (Value × List (Import × Contract))
  | 0, _ => none
  | n + 1, e => match e with
    | .lit v => some (v, [])
    | .bare b => compile r constant n b
    | .name x => do
      let c ← r.constants.find? fun c => c.name = x
      if c.isPublic then some (c.value, []) else none
    | .op o l r' => do
      let (a, na) ← compile r constant n l
      let (b, nb) ← compile r constant n r'
      some (← o.apply a b, na ++ nb)
    | .local x v b => do
      let (a, na) ← compile r constant n v
      let (c, nc) ← compile r constant n (subst n [(x, .lit a)] b)
      some (c, na ++ nc)
    | .call f args => do
      let done ← every (args.map (compile r constant n))
      let values := done.map (·.1)
      let needs := done.flatMap (·.2)
      match r.inlines.find? fun i => i.name = f with
      | some i =>
        if i.params.length = args.length && (!constant || i.isConstexpr) then do
          let (v, more) ← compile r constant n
            (subst n (i.params.zip (values.map .lit)) i.body)
          some (v, needs ++ more)
        else none
      | none => do
        let g ← r.functions.find? fun g => g.name = f
        if g.arity = args.length && !constant then
          some (.int (g.returns values), needs ++ [(⟨f, "V1", .call⟩, .function g.arity)])
        else none

/-- One use in the client's source. -/
inductive Use where
  | value (e : Expr)
  /-- `e` where only a constant expression is allowed. -/
  | bound (e : Expr)
  | read (object : String)
  | store (object : String)
  /-- Store under one name, then have the value read under another. -/
  | storeThenRead (stored read : String) (v : Int)

/-- More than the nesting of any client expression below. -/
def depth : Nat := 12

/-- The object a use names, if the client may name it and the linker finds it. -/
def Release.object (r : Release) (x : String) : Option Object :=
  (r.objects.find? fun o => o.name = x).filter fun o => o.isPublic && o.exported

def Release.need (r : Release) (o : Object) (a : Action) : Import × Contract :=
  (⟨o.name, o.version, a⟩, r.contract o)

/-- An access of an object. The client may be linked with a copy of it. -/
def Release.access (r : Release) (o : Object) (a : Action) : List (Import × Contract) :=
  [r.need o a, r.need o (.copy o.align)]

def build (r : Release) : Use → Option (Result × List (Import × Contract))
  | .value e => do
    let (v, needs) ← compile r false depth (← expand r.macros depth [] e)
    some (.value v, needs)
  | .bound e => do
    let (v, needs) ← compile r true depth (← expand r.macros depth [] e)
    some (.value v, needs)
  | .read x => (r.object x).map fun o => (.stored, r.access o .read)
  | .store x => do
    let o ← r.object x
    if o.isConst then none else some (.stored, r.access o .store)
  | .storeThenRead x y v => match r.object x, r.object y with
    | some o, some p =>
      if o.isConst then none
      else some (if o.storage = p.storage then .value (.int v) else .stored,
        r.access o .store)
    | _, _ => none

/-- One edit: both releases and the client's uses. -/
structure TextEdit where
  cls : String
  edit : String
  old : Release
  new : Release
  uses : List Use

def imports (r : Release) (uses : List Use) : List (Import × Contract) :=
  uses.flatMap fun u => ((build r u).map (·.2)).getD []

def results (r : Release) (uses : List Use) : List (Option Result) :=
  uses.map fun u => (build r u).map (·.1)

def TextEdit.row (e : TextEdit) : Row :=
  { cls := e.cls, edit := e.edit
    old := oldClient (imports e.old e.uses) e.new.exports
    rebuilt := rebuilt (results e.old e.uses) (results e.new e.uses) }

/-- The old source compiles, links and runs against the old release. -/
def TextEdit.wellFormed (e : TextEdit) : Bool :=
  (results e.old e.uses).all Option.isSome &&
    decide (oldClient (imports e.old e.uses) e.old.exports = .keeps)

end AbiLean.ApiBasis.HeaderText
