/-
What an edit of one queue-based function declaration does to a SYCL library's
clients.

`SyclHostSlots.lean` changes one type in one slot. This file changes the
declaration: it adds, drops, moves and swaps parameters, adds and withdraws
overloads, and changes the qualifiers, the namespace and the linkage. For each
client call form it states two answers: what an already-built client meets with
the new library, and what the unchanged client source meets with the new header.

Calls follow the Itanium C++ ABI on x86-64. No declaration here has more than six
integer arguments, so every argument is in a register. The compilers of
`abiforge/run/sycl_evolution.py` build and run each client and can contradict
every answer.
-/

namespace AbiLean.SyclEvolution

/-! ## Declarations -/

/-- What a parameter means. The name of the parameter tells it to a reader; two
roles can have one type. -/
inductive Role
  | queue | handler | context | device | count | alpha | beta | usm | usmDouble
  | buffer | dependencies | properties | batch
  /-- The object of a member call. -/
  | self
  /-- The address where the callee constructs the result. -/
  | result
  deriving DecidableEq, Repr

inductive Shape
  | free | method | static | constructor | virtual | template | headerOnly | cLinkage
  deriving DecidableEq, Repr

def Shape.all : List Shape :=
  [.free, .method, .static, .constructor, .virtual, .template, .headerOnly, .cLinkage]

theorem Shape.all_complete (shape : Shape) : shape ∈ Shape.all := by
  cases shape <;> decide

structure Param where
  role : Role
  /-- The default argument, as a value that a client can observe. -/
  default : Option Nat := none
  deriving DecidableEq, Repr

structure Decl where
  params : List Param
  /-- Returns an event; a declaration without it returns `void`. -/
  returns : Bool := true
  const : Bool := false
  noexcept : Bool := false
  explicit : Bool := false
  deleted : Bool := false
  hidden : Bool := false
  inline : Bool := false
  /-- A template instance that the library does not instantiate. -/
  absent : Bool := false
  /-- The version namespace around the declaration. -/
  version : String := ""
  deriving DecidableEq, Repr

/-- One side of an edit: its overloads in declaration order. -/
structure Side where
  decls : List Decl
  /-- The namespace that an unqualified name reaches. -/
  current : String := ""
  /-- The namespace that the name `v1` reaches. -/
  v1 : String := ""
  deriving DecidableEq, Repr

/-! ## The binary interface of a declaration -/

/-- A parameter's type. A C wrapper passes every SYCL object as an address. -/
def typeOf (shape : Shape) : Role → String
  | .queue => if shape = .cLinkage then "void *" else "queue &"
  | .handler => "handler &"
  | .context => if shape = .cLinkage then "void *" else "const context &"
  | .device => if shape = .cLinkage then "void *" else "const device &"
  | .count | .batch => "int64_t"
  | .alpha | .beta => "float"
  | .usm => "float *"
  | .usmDouble => "double *"
  | .buffer => "buffer<float> &"
  | .dependencies =>
      if shape = .cLinkage then "const void *" else "const vector<event> &"
  | .properties =>
      if shape = .cLinkage then "const void *" else "const property_list &"
  | .self | .result => "address"

def Decl.types (shape : Shape) (decl : Decl) : List String :=
  decl.params.map fun param => typeOf shape param.role

def Decl.roles (decl : Decl) : List Role := decl.params.map Param.role

/-- What the linker name encodes. Only a template instance encodes its result.
Default arguments, `noexcept` and `explicit` are never part of it. -/
structure Name where
  version : String
  types : List String
  const : Bool
  returns : Option Bool
  deriving DecidableEq, Repr

def name (shape : Shape) (decl : Decl) : Name :=
  if shape = .cLinkage then ⟨"", [], false, none⟩
  else ⟨decl.version, decl.types shape, decl.const,
    if shape = .template then some decl.returns else none⟩

def exported (shape : Shape) (decl : Decl) : Bool :=
  -- The library's table refers to an inline virtual function, so it has a copy.
  !((decl.inline && shape != .virtual) || decl.hidden || decl.deleted || decl.absent)

/-- `float` arguments use the vector registers, all others the integer ones. -/
def floating : Role → Bool
  | .alpha | .beta => true
  | _ => false

/-- The arguments in passing order, the implicit ones first. An event is not
trivially copyable, so its result address goes first of all. -/
def arguments (shape : Shape) (decl : Decl) : List Role :=
  (if decl.returns && shape != .cLinkage && shape != .constructor
    then [.result] else []) ++
  (if shape = .method ∨ shape = .constructor ∨ shape = .virtual
    then [.self] else []) ++
  decl.roles

/-- Each register that the callee reads holds what the caller put there. -/
def reads (shape : Shape) (caller callee : Decl) : Bool :=
  let bank (vector : Bool) (decl : Decl) :=
    (arguments shape decl).filter fun role => floating role == vector
  (bank false callee).isPrefixOf (bank false caller) &&
    (bank true callee).isPrefixOf (bank true caller)

/-! ## Client call forms -/

inductive Form
  /-- Passes every argument without a default. -/
  | positional
  /-- Also passes the dependencies, to the overload that takes them. -/
  | dependencies
  /-- Initializes an event with the result of a positional call. -/
  | result
  /-- Calls through a pointer of the old type. -/
  | address
  /-- The same, through a pointer type that repeats the old `noexcept`. -/
  | guarantee
  /-- Calls the old second overload with its own data argument. -/
  | other
  /-- Overrides the virtual function; the library calls it. -/
  | overriding
  /-- Names the class in the call, as an override does to reach its base. The call
  goes to the linker name and not through the table. -/
  | direct
  /-- Copy-list-initializes the object. -/
  | braced
  /-- Names the version namespace. -/
  | qualified
  deriving DecidableEq, Repr

def Form.all : List Form :=
  [.positional, .dependencies, .result, .address, .guarantee, .other, .overriding, .direct,
   .braced, .qualified]

theorem Form.all_complete (form : Form) : form ∈ Form.all := by
  cases form <;> decide

def Decl.required (decl : Decl) : List Role :=
  (decl.params.filter fun param => param.default.isNone).map Param.role

/-- The old overload a form calls, its index, and the arguments it writes. -/
def target (old : Side) (form : Form) : Option (Nat × Decl × List Role) := do
  let first ← old.decls.head?
  let second := old.decls[1]?
  match form with
  | .positional | .result | .direct | .braced | .qualified => some (0, first, first.required)
  | .address | .guarantee | .overriding => some (0, first, first.roles)
  | .dependencies =>
      let takes (decl : Decl) := decl.roles.contains .dependencies
      if takes first then
        if first.required.contains .dependencies then none
        else some (0, first, first.roles)
      else match second with
        | some decl =>
            if takes decl then some (1, decl, decl.required ++
              if decl.required.contains .dependencies then [] else [.dependencies])
            else none
        | none => none
  | .other => match second with
      | some decl =>
          if decl.roles.any [Role.usm, .usmDouble, .buffer].contains &&
              !first.roles.any (fun role =>
                [Role.usm, .usmDouble, .buffer].contains role &&
                  decl.roles.contains role)
          then some (1, decl, decl.required) else none
      | none => none

/-- Whether a client of the old library can use the form. -/
def Form.available (form : Form) (shape : Shape) (old new : Side) : Bool :=
  (target old form).isSome &&
  match form with
  | .positional | .dependencies | .other => true
  | .result => shape != .constructor && (old.decls.head?.map Decl.returns).getD false
  | .address => shape != .constructor
  | .guarantee => shape != .constructor && (old.decls.head?.map Decl.noexcept).getD false
  | .overriding | .direct => shape = .virtual
  | .braced => shape = .constructor && !(old.decls.any Decl.explicit)
  | .qualified => old.current != "" && old.current != new.current

/-! ## The already-built client -/

inductive Built
  | runs
  /-- The loader does not find the symbol. -/
  | unlinked
  /-- The call arrives, and an argument or the result does not. -/
  | garbled
  deriving DecidableEq, Repr

/-- What the call that *caller* compiled does in *callee*. An argument that the
client wrote and the callee never reads is lost. -/
def delivers (shape : Shape) (usesResult : Bool) (caller callee : Decl)
    (written : List Role) : Built :=
  if reads shape caller callee && written.all callee.roles.contains &&
      (!usesResult || callee.returns) then .runs else .garbled

/-- The library calls every virtual function of the new class on an object whose
table and first function come from the old client. -/
def dispatches (old new : Side) : Bool :=
  new.decls.length ≤ old.decls.length &&
  (new.decls.zip old.decls).all (fun (caller, callee) =>
    caller.deleted || reads .virtual caller callee) &&
  (new.decls.head?.map fun decl => !decl.deleted).getD false

def built (shape : Shape) (old new : Side) (form : Form) : Option Built := do
  let (index, caller, written) ← target old form
  if shape = .virtual && form != .direct then
    -- The factory and the dispatcher are exported under the class's name.
    if !(new.decls.any fun decl => decl.version == caller.version) then
      return .unlinked
    if form = .overriding then
      -- The client's table refers to the functions it inherits.
      let inherited := (old.decls.drop 1).filter fun decl => !decl.inline
      if !inherited.all (fun decl => new.decls.any fun other =>
          exported shape other && name shape other == name shape decl) then
        return .unlinked
      return if dispatches old { new with
          decls := new.decls.filter fun decl => decl.version == caller.version }
        then .runs else .garbled
    match (new.decls.filter fun decl => decl.version == caller.version)[index]? with
    | none => return .garbled
    | some callee =>
        return if callee.deleted then .garbled
          else delivers shape (form = .result) caller callee written
  if caller.inline then return .runs
  match new.decls.find? fun decl =>
      exported shape decl && name shape decl == name shape caller with
  | none => return .unlinked
  | some callee => return delivers shape (form = .result) caller callee written

/-! ## The unchanged client source -/

inductive Rebuilt
  /-- Compiles, links and passes the same meaning. -/
  | same
  /-- Compiles and links, and an argument that the client wrote gets another role. -/
  | altered
  /-- Compiles and links, and an argument that the client left to the library gets
  another default. -/
  | revalued
  | unlinked
  | rejected
  deriving DecidableEq, Repr

/-- The implicit conversions between the types of this space. -/
def converts (source target : String) : Bool :=
  let numbers := ["int64_t", "float"]
  let objects := ["void *", "float *", "double *"]
  source == target || (numbers.contains source && numbers.contains target) ||
    (target == "void *" && objects.contains source) ||
    (target == "const void *" &&
      (objects.contains source || source == "const void *"))

def accepts (shape : Shape) (args : List Role) (decl : Decl) : Bool :=
  args.length ≤ decl.params.length &&
  ((decl.params.drop args.length).all fun param => param.default.isSome) &&
  (args.zip decl.params).all fun (arg, param) =>
    converts (typeOf shape arg) (typeOf shape param.role)

def exact (shape : Shape) (args : List Role) (decl : Decl) : Bool :=
  (args.zip decl.params).all fun (arg, param) =>
    typeOf shape arg == typeOf shape param.role

/-- Overload resolution: the one viable declaration, or the one that needs no
conversion. `none` is no match or an ambiguous call. -/
def resolve (shape : Shape) (args : List Role) (decls : List Decl) : Option Decl :=
  match decls.filter (accepts shape args) with
  | [only] => some only
  | viable => match viable.filter (exact shape args) with
    | [only] => some only
    | _ => none

/-- A template header declares every element type, instantiated or not. -/
def declared (shape : Shape) (side : Side) (version : String) : List Decl :=
  let here := side.decls.filter fun decl => decl.version == version
  if shape != .template then here
  else
    let other : Role → Role
      | .usm => .usmDouble | .usmDouble => .usm | role => role
    let siblings := here.map fun decl =>
      { decl with
        params := decl.params.map fun param => { param with role := other param.role }
        absent := true }
    here ++ siblings.filter fun decl =>
      decl.roles.contains .usmDouble &&
        !(here.any fun known => name shape known == name shape decl)

/-- The declaration's type is that of the old one. A `noexcept` function has a
type of its own and converts to the other one only ([conv.fctptr]). -/
def sameType (shape : Shape) (old new : Decl) : Bool :=
  new.types shape == old.types shape && new.const == old.const &&
    new.returns == old.returns

def binds (shape : Shape) (form : Form) (decl : Decl) : Bool :=
  (shape = .virtual && form != .direct) || decl.inline || exported shape decl

/-- The defaults that the client relied on, where the new function has them. -/
def keepsDefaults (args : List Role) (old new : Decl) : Bool :=
  (old.params.drop args.length).all fun param =>
    match new.params.find? fun other => other.role = param.role with
    | some other => other.default == param.default
    | none => true

def rebuilt (shape : Shape) (old new : Side) (form : Form) : Option Rebuilt := do
  let (_, caller, args) ← target old form
  let candidates := declared shape new
    (if form = .qualified then new.v1 else new.current)
  let chosen := match form with
    | .address => candidates.find? (sameType shape caller)
    | .guarantee => candidates.find? fun decl =>
        sameType shape caller decl && decl.noexcept
    | .overriding => candidates.find? fun decl =>
        sameType shape caller decl && (!decl.noexcept || caller.noexcept)
    | _ => resolve shape args (candidates.filter fun decl =>
        !caller.const || decl.const)
  match chosen with
  | none => return .rejected
  | some decl =>
      if decl.deleted || (form = .braced && decl.explicit) ||
          (form = .result && !decl.returns) then return .rejected
      if !binds shape form decl then return .unlinked
      return if !args.isPrefixOf decl.roles then .altered
        else if keepsDefaults args caller decl then .same else .revalued

/-! ## The least a report must say -/

inductive Impact
  | none
  /-- Only a client that wrote the lost guarantee into a type of its own. -/
  | risk
  | sourceBreak | binaryBreak
  deriving DecidableEq, Repr

def forms (shape : Shape) (old new : Side) : List Form :=
  Form.all.filter fun form => form.available shape old new

/-- Whether all that a built call through a C name loses is an argument that the new
function has no parameter for. Every parameter still reads its own register, so the
call interface is preserved (ADR-094 D8, `rem_compatible_iff`) and only the source
breaks. The client's value has no effect any more: `built` calls that garbled. -/
def ignored (shape : Shape) (old new : Side) (form : Form) : Bool :=
  shape = .cLinkage && match target old form with
  | none => false
  | some (_, caller, _) => match new.decls.find? fun decl =>
        exported shape decl && name shape decl == name shape caller with
    | none => false
    | some callee => reads shape caller callee && (form != .result || callee.returns)

/-- The C function takes the same parameters in another order. An integer and a
floating argument keep their registers on x86-64 System V, so the clients still run.
An ABI that assigns registers by position delivers wrong values, and nothing in the
name shows it, so this is a break on every platform (catalog case 201). -/
def reordered (shape : Shape) (old new : Side) : Bool :=
  shape = .cLinkage && match old.decls, new.decls with
  | [before], [after] =>
      before.params != after.params && before.params.isPerm after.params
  | _, _ => false

def impact (shape : Shape) (old new : Side) : Impact :=
  let used := forms shape old new
  let keeps (form : Form) := [some Rebuilt.same, some .revalued].contains
    (rebuilt shape old new form)
  if reordered shape old new || used.any fun form =>
      built shape old new form != some .runs && !ignored shape old new form then
    .binaryBreak
  else if used.any fun form => form != .guarantee && !keeps form then .sourceBreak
  else if used.all keeps then .none
  else .risk

/-! ## The edits -/

def base : List Param :=
  [⟨.queue, none⟩, ⟨.count, none⟩, ⟨.alpha, none⟩, ⟨.beta, none⟩, ⟨.usm, none⟩]

private def usm (more : List Param := []) : Decl := { params := base ++ more }

private def with_ (role : Role) (default : Option Nat := none) : Decl :=
  usm [⟨role, default⟩]

/-- The base declaration with another data argument. -/
private def data (role : Role) : Decl := { params := base.dropLast ++ [⟨role, none⟩] }

private def roles (list : List Role) : Decl :=
  { params := list.map fun role => ⟨role, none⟩ }

private def side (decls : List Decl) : Side := { decls }

private def versioned (current v1 : String) (versions : List String) : Side :=
  { decls := versions.map fun version => { usm with version }, current, v1 }

def edits : List (String × Side × Side) :=
  let deps := with_ .dependencies
  let depsDefault := with_ .dependencies (some 0)
  let props := with_ .properties
  let propsDefault := with_ .properties (some 0)
  let one (old new : Decl) := (side [old], side [new])
  let v1 := versioned "v1" "v1" ["v1"]
  [("deps_append", one usm deps),
   ("deps_default", one usm depsDefault),
   ("deps_overload", (side [usm], side [usm, deps])),
   ("deps_ambiguous", (side [usm], side [usm, depsDefault])),
   ("deps_drop", one deps usm),
   ("deps_drop_default", one depsDefault usm),
   ("deps_overload_drop", (side [usm, deps], side [usm])),
   ("deps_default_removed", one depsDefault deps),
   ("deps_default_added", one deps depsDefault),
   ("props_append", one usm props),
   ("props_default", one usm propsDefault),
   ("props_overload", (side [usm], side [usm, props])),
   ("props_ambiguous", (side [usm], side [usm, propsDefault])),
   ("queue_last", one usm (roles [.count, .alpha, .beta, .usm, .queue])),
   ("swap_same", one usm (roles [.queue, .count, .beta, .alpha, .usm])),
   ("swap_registers", one usm (roles [.queue, .count, .alpha, .usm, .beta])),
   ("swap_types", one usm (roles [.queue, .usm, .alpha, .beta, .count])),
   ("queue_to_handler", one usm (roles [.handler, .count, .alpha, .beta, .usm])),
   ("queue_to_context",
     one usm (roles [.context, .device, .count, .alpha, .beta, .usm])),
   ("void_to_event", one { usm with returns := false } usm),
   ("event_to_void", one usm { usm with returns := false }),
   ("buffer_added", (side [usm], side [usm, data .buffer])),
   ("buffer_dropped", (side [usm, data .buffer], side [usm])),
   ("usm_added", (side [data .buffer], side [data .buffer, usm])),
   ("usm_dropped", (side [usm, data .buffer], side [data .buffer])),
   ("usm_to_buffer", one usm (data .buffer)),
   ("buffer_to_usm", one (data .buffer) usm),
   ("batch_default_changed", one (with_ .batch (some 1)) (with_ .batch (some 4))),
   ("batch_default_removed", one (with_ .batch (some 1)) (with_ .batch)),
   ("batch_default_added", one (with_ .batch) (with_ .batch (some 1))),
   ("element_added", (side [usm], side [usm, data .usmDouble])),
   ("element_dropped", (side [usm, data .usmDouble], side [usm])),
   ("noexcept_added", one usm { usm with noexcept := true }),
   ("noexcept_removed", one { usm with noexcept := true } usm),
   ("const_added", one usm { usm with const := true }),
   ("const_removed", one { usm with const := true } usm),
   ("explicit_added", one usm { usm with explicit := true }),
   ("explicit_removed", one { usm with explicit := true } usm),
   -- A discarded result gets a warning, so the attribute is not in the model.
   ("nodiscard_added", one usm usm),
   ("nodiscard_removed", one usm usm),
   ("deleted", one usm { usm with deleted := true }),
   ("hidden", one usm { usm with hidden := true }),
   ("to_inline", one usm { usm with inline := true }),
   ("from_inline", one { usm with inline := true } usm),
   ("namespace_renamed", (v1, versioned "v2" "" ["v2"])),
   ("namespace_aliased", (v1, versioned "v2" "v2" ["v2"])),
   ("namespace_kept", (v1, versioned "v2" "v1" ["v2", "v1"]))]

/-- Where the edit exists. C has no overloads and no element types, its opaque
queue and handler are one type, and a header-only function has no linkage. -/
def admits (shape : Shape) (edit : String) (old new : Side) : Bool :=
  let among (names : List String) := names.contains edit
  match shape with
  | .cLinkage => old.decls.length == 1 && new.decls.length == 1 &&
      !among ["queue_to_handler", "usm_to_buffer", "buffer_to_usm", "const_added",
        "const_removed", "explicit_added", "explicit_removed"]
  | .constructor => !among ["void_to_event", "event_to_void", "const_added",
      "const_removed", "nodiscard_added", "nodiscard_removed"]
  | .headerOnly => !among ["hidden", "to_inline", "from_inline", "const_added",
      "const_removed", "explicit_added", "explicit_removed"]
  | .method | .virtual => !among ["explicit_added", "explicit_removed"]
  | .free | .static | .template => !among ["const_added", "const_removed",
      "explicit_added", "explicit_removed"]

/-- A header-only function is inline on both sides. -/
def at_ (shape : Shape) (side : Side) : Side :=
  if shape = .headerOnly then
    { side with decls := side.decls.map fun decl => { decl with inline := true } }
  else side

/-- The library cells: `(shape, edit, old, new)`. -/
def cells : List (Shape × String × Side × Side) :=
  Shape.all.flatMap fun shape =>
    (edits.filter fun (edit, old, new) => admits shape edit old new).map
      fun (edit, old, new) => (shape, edit, at_ shape old, at_ shape new)

/-! ## Properties -/

/-- A default argument keeps the source and not the binary: no linker name
encodes it, and the parameter itself is encoded. -/
theorem default_is_not_named (shape : Shape) (decl : Decl) (value : Option Nat)
    (role : Role) (before : List Param) :
    name shape { decl with params := before ++ [⟨role, value⟩] } =
      name shape { decl with params := before ++ [⟨role, none⟩] } := by
  simp [name, Decl.types]

theorem appended_parameter_renames (shape : Shape) (decl : Decl) (param : Param)
    (mangled : shape ≠ .cLinkage) :
    name shape { decl with params := decl.params ++ [param] } ≠ name shape decl := by
  intro equal
  have lengths := congrArg (fun known => known.types.length) equal
  simp [name, mangled, Decl.types] at lengths

/-- An unchanged name with an unchanged meaning always arrives. -/
theorem reads_self (shape : Shape) (decl : Decl) : reads shape decl decl = true := by
  simp [reads, List.isPrefixOf_iff_prefix]

/-- A client of a header-only function has its own copy. -/
theorem header_only_keeps_binaries :
    (cells.filter fun cell => cell.1 = .headerOnly).all (fun (shape, _, old, new) =>
      (forms shape old new).all fun form =>
        built shape old new form == some .runs) = true := by decide +kernel

/-- Overloads added beside the old function keep the clients of every shape but
a virtual one, whose derived classes have no slot for them. -/
theorem overload_added_iff_virtual :
    (cells.filter fun cell =>
      ["deps_overload", "props_overload", "buffer_added", "element_added"].contains
        cell.2.1).all (fun (shape, _, old, new) =>
          decide (impact shape old new = .binaryBreak ↔ shape = .virtual)) = true := by
  decide +kernel

/-- No edit gives an old client a wrong argument through a mangled name, except
where the types stay: a swap of equal types, and a changed result. -/
theorem names_guard_arguments :
    (cells.filter fun cell => ![Shape.virtual, .cLinkage].contains cell.1).all
      (fun (shape, edit, old, new) =>
        ["swap_same", "event_to_void", "void_to_event"].contains edit ||
        (forms shape old new).all fun form =>
          built shape old new form != some .garbled) = true := by decide +kernel

/-- A C wrapper always links while the function exists. -/
theorem c_wrapper_links :
    (cells.filter fun cell => cell.1 = .cLinkage).all (fun (shape, edit, old, new) =>
      ["deleted", "hidden", "to_inline"].contains edit ||
      (forms shape old new).all fun form =>
        built shape old new form != some .unlinked) = true := by decide +kernel

/-! ## Export -/

theorem space_size : cells.length = 328 := by decide +kernel

theorem client_count :
    (cells.map fun (shape, _, old, new) => (forms shape old new).length).sum = 1099 := by
  decide +kernel

theorem edit_names_distinct : (edits.map Prod.fst).Nodup := by decide +kernel

def Shape.text : Shape → String
  | .free => "free" | .method => "method" | .static => "static"
  | .constructor => "constructor" | .virtual => "virtual" | .template => "template"
  | .headerOnly => "header_only" | .cLinkage => "c_linkage"

def Form.text : Form → String
  | .positional => "positional" | .dependencies => "dependencies"
  | .result => "result" | .direct => "direct" | .address => "address"
  | .guarantee => "guarantee" | .other => "other"
  | .overriding => "overriding" | .braced => "braced" | .qualified => "qualified"

def Built.text : Built → String
  | .runs => "runs" | .unlinked => "unlinked" | .garbled => "garbled"

def Rebuilt.text : Rebuilt → String
  | .same => "same" | .altered => "altered"
  | .revalued => "revalued" | .unlinked => "unlinked"
  | .rejected => "rejected"

def Impact.text : Impact → String
  | .none => "COMPATIBLE" | .risk => "COMPATIBLE_WITH_RISK"
  | .sourceBreak => "API_BREAK" | .binaryBreak => "BREAKING"

end AbiLean.SyclEvolution
