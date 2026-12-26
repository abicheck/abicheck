import AbiLean.SyclLaunch

/-
What an edit of a library's device interface does to an old client.

A SYCL library carries kernels, specialization constants, device globals, device
functions and one image per kind of device. A client reaches them in two ways:

* a *device client* names them: it launches a kernel by its name with its own
  arguments, sets a constant or a global, or calls a device function;
* a *host client* only calls host functions. The library then launches its own
  kernels, so both ends of each argument list change together.

Each section states what the runtime does, proves when an old device client
breaks, and proves what a host client meets. The families enumerate the closed
space that `abiforge/model/sycl_device_space.py` compiles.
-/

namespace AbiLean.SyclDeviceInterface

/-! ## Kernel arguments -/

/-- One native argument of a device kernel. The compiler removes an argument that
the kernel never reads and records its position: it is not `live`. -/
structure Param (Shape : Type) where
  shape : Shape
  live : Bool
  deriving DecidableEq, Repr

/-- What a client puts in one position: the bytes of some shape. -/
structure Value (Shape : Type) where
  shape : Shape
  payload : Nat

variable {Shape : Type} [DecidableEq Shape]

/-- The values that the kernel sees, or `none` for a launch that the runtime
rejects or whose bytes the kernel reads as another shape. A position past the
last argument is rejected; a removed argument is skipped. -/
def launch : List (Param Shape) → List (Value Shape) → Option (List Nat)
  | [], [] => some []
  | [], _ :: _ => none
  | p :: ps, [] => if p.live then none else launch ps []
  | p :: ps, v :: vs =>
    if p.live then
      if v.shape = p.shape then (launch ps vs).map (v.payload :: ·) else none
    else launch ps vs

/-- A client compiled against the old kernel gives each argument its old shape. -/
def WrittenFor (old : List (Param Shape)) (values : List (Value Shape)) : Prop :=
  values.map Value.shape = old.map Param.shape

def LaunchBreaks (old new : List (Param Shape)) : Prop :=
  ∃ values, WrittenFor old values ∧ launch new values = none

def launchBreaks : List (Param Shape) → List (Param Shape) → Bool
  | [], [] => false
  | _ :: _, [] => true
  | [], n :: ns => n.live || launchBreaks [] ns
  | o :: os, n :: ns => (n.live && decide (o.shape ≠ n.shape)) || launchBreaks os ns

/-- The answer does not depend on the values. -/
theorem launch_none_iff (new : List (Param Shape)) :
    ∀ (old : List (Param Shape)) (values : List (Value Shape)), WrittenFor old values →
      (launch new values = none ↔ launchBreaks old new = true) := by
  induction new with
  | nil =>
    intro old values written
    cases old <;> cases values <;> simp_all [WrittenFor, launch, launchBreaks]
  | cons n ns ih =>
    intro old values written
    cases old with
    | nil =>
      cases values with
      | nil =>
        have rest := ih [] [] rfl
        cases live : n.live <;> simp [launch, launchBreaks, live, rest]
      | cons v vs => simp [WrittenFor] at written
    | cons o os =>
      cases values with
      | nil => simp [WrittenFor] at written
      | cons v vs =>
        simp only [WrittenFor, List.map_cons, List.cons.injEq] at written
        have rest := ih os vs written.2
        cases live : n.live
        · simp [launch, launchBreaks, live, rest]
        · by_cases same : o.shape = n.shape
          · simp [launch, launchBreaks, live, written.1, same, rest]
          · simp [launch, launchBreaks, live, written.1, same]

theorem launch_breaks_iff (old new : List (Param Shape)) :
    LaunchBreaks old new ↔ launchBreaks old new = true := by
  constructor
  · rintro ⟨values, written, rejected⟩
    exact (launch_none_iff new old values written).1 rejected
  · intro breaks
    refine ⟨old.map fun p => ⟨p.shape, 0⟩, ?_, ?_⟩
    · simp [WrittenFor, Function.comp_def]
    · exact (launch_none_iff new old _ (by simp [WrittenFor, Function.comp_def])).2 breaks

theorem unchanged_launch (kernel : List (Param Shape)) :
    launchBreaks kernel kernel = false := by
  induction kernel with
  | nil => rfl
  | cons p ps ih => simp [launchBreaks, ih]

/-- A host client never breaks: the new library launches its own kernel with its
own arguments. -/
theorem host_client_launches (kernel : List (Param Shape)) (values : List (Value Shape))
    (own : WrittenFor kernel values) : launch kernel values ≠ none := by
  rw [Ne, launch_none_iff kernel kernel values own, unchanged_launch]
  simp

/-- What a device image records: no shape for a removed argument. -/
def recorded (kernel : List (Param Shape)) : List (Option Shape) :=
  kernel.map fun p => if p.live then some p.shape else none

/-- The change that the two records establish. -/
def recordedBreak : List (Option Shape) → List (Option Shape) → Bool
  | [], [] => false
  | _ :: _, [] => true
  | [], n :: ns => n.isSome || recordedBreak [] ns
  | some o :: os, some n :: ns => decide (o ≠ n) || recordedBreak os ns
  | _ :: os, _ :: ns => recordedBreak os ns

/-- A report from the records alone is never a false alarm. -/
theorem recorded_break_is_real (new : List (Param Shape)) :
    ∀ old : List (Param Shape), recordedBreak (recorded old) (recorded new) = true →
      launchBreaks old new = true := by
  induction new with
  | nil => intro old; cases old <;> simp [recorded, recordedBreak, launchBreaks]
  | cons n ns ih =>
    intro old
    cases old with
    | nil =>
      have rest := ih []
      cases live : n.live <;>
        simp_all [recorded, recordedBreak, launchBreaks]
    | cons o os =>
      have rest := ih os
      simp only [recorded] at rest
      cases old_live : o.live <;> cases live : n.live <;>
        simp only [recorded, recordedBreak, launchBreaks, List.map_cons, old_live, live,
          Bool.true_and, Bool.false_and, Bool.false_or, Bool.or_eq_true, if_true,
          Bool.false_eq_true, if_false]
      · exact rest
      · exact fun h => .inr (rest h)
      · exact rest
      · exact fun h => h.imp id rest

/-- It misses a break only when the new kernel reads an argument that the old one
did not: the old image does not say which shape its clients give. -/
theorem missed_break_reads_a_removed_argument (new : List (Param Shape)) :
    ∀ old : List (Param Shape), launchBreaks old new = true →
      recordedBreak (recorded old) (recorded new) = false →
      ∃ pair ∈ old.zip new, pair.1.live = false ∧ pair.2.live = true ∧
        pair.1.shape ≠ pair.2.shape := by
  induction new with
  | nil => intro old; cases old <;> simp [recorded, recordedBreak, launchBreaks]
  | cons n ns ih =>
    intro old breaks hidden
    cases old with
    | nil =>
      have same : ∀ ms : List (Param Shape),
          recordedBreak [] (recorded ms) = launchBreaks [] ms := by
        intro ms
        induction ms with
        | nil => rfl
        | cons m ms ihm => cases live : m.live <;> simp_all [recorded, recordedBreak, launchBreaks]
      have := same (n :: ns)
      simp only [recorded, List.map_nil] at hidden this
      rw [this, breaks] at hidden
      cases hidden
    | cons o os =>
      by_cases here : o.live = false ∧ n.live = true ∧ o.shape ≠ n.shape
      · exact ⟨(o, n), by simp, here⟩
      · have rest : launchBreaks os ns = true ∧
            recordedBreak (recorded os) (recorded ns) = false := by
          simp only [recorded] at hidden ⊢
          cases old_live : o.live <;> cases live : n.live <;>
            by_cases same : o.shape = n.shape <;>
            simp_all [recordedBreak, launchBreaks]
        obtain ⟨pair, member, facts⟩ := ih os rest.1 rest.2
        exact ⟨pair, by simp [member], facts⟩

/-- The argument types of the enumerated kernels. -/
inductive Token
  | i32 | f32 | i64 | ptr | record | accessor | localAccessor | dead
  deriving DecidableEq, Repr

def Token.all : List Token :=
  [.i32, .f32, .i64, .ptr, .record, .accessor, .localAccessor, .dead]

def Token.text : Token → String
  | .i32 => "i32" | .f32 => "f32" | .i64 => "i64" | .ptr => "ptr"
  | .record => "record" | .accessor => "accessor" | .localAccessor => "local"
  | .dead => "dead"

inductive Native
  | i32 | f32 | i64 | globalPointer | record | localPointer | range | offset
  deriving DecidableEq, Repr

def Native.text : Native → String
  | .i32 => "i32" | .f32 => "f32" | .i64 => "i64" | .globalPointer => "global"
  | .record => "record" | .localPointer => "local" | .range => "range"
  | .offset => "offset"

/-- An accessor is four native arguments: its pointer, two ranges and an offset.
The kernels here read element 0, so the ranges are removed. -/
def Token.params : Token → List (Param Native)
  | .i32 => [⟨.i32, true⟩]
  | .f32 => [⟨.f32, true⟩]
  | .i64 => [⟨.i64, true⟩]
  | .ptr => [⟨.globalPointer, true⟩]
  | .record => [⟨.record, true⟩]
  | .accessor =>
    [⟨.globalPointer, true⟩, ⟨.range, false⟩, ⟨.range, false⟩, ⟨.offset, true⟩]
  | .localAccessor =>
    [⟨.localPointer, true⟩, ⟨.range, false⟩, ⟨.range, false⟩, ⟨.offset, false⟩]
  | .dead => [⟨.i32, false⟩]

def kernelParams (tokens : List Token) : List (Param Native) :=
  tokens.flatMap Token.params

/-- The type that a header declares: an unused `int` is an `int`. -/
def Token.declared : Token → Token
  | .dead => .i32
  | t => t

def argumentLists : List (List Token) :=
  [[]] ++ Token.all.map (fun t => [t]) ++
    Token.all.flatMap fun first => Token.all.map fun second => [first, second]

def argumentText (tokens : List Token) : String :=
  if tokens.isEmpty then "none" else "+".intercalate (tokens.map Token.text)

/-- Over the enumerated kernels a break always shows in the declared types, so
headers see what the records hide. -/
theorem declared_types_show_every_break :
    ∀ old ∈ argumentLists, ∀ new ∈ argumentLists,
      launchBreaks (kernelParams old) (kernelParams new) = true →
        old.map Token.declared ≠ new.map Token.declared := by
  decide +kernel

/-! ## Images -/

inductive Target
  | spirv | cpuNative | gpuNative | nvidia
  deriving DecidableEq, Repr

def Target.all : List Target := [.spirv, .cpuNative, .gpuNative, .nvidia]

def Target.text : Target → String
  | .spirv => "spir64" | .cpuNative => "spir64_x86_64"
  | .gpuNative => "spir64_gen" | .nvidia => "nvptx64"

/-- A device by the images that it can run. `compiles`: it has an online
compiler and so takes SPIR-V. `listed`: the ahead-of-time image holds code for
this GPU product. -/
inductive Device
  | cpu (compiles : Bool)
  | gpu (compiles listed : Bool)
  | nvidia
  deriving DecidableEq, Repr

def Device.all : List Device :=
  [.cpu true, .cpu false, .gpu true true, .gpu true false, .gpu false true,
   .gpu false false, .nvidia]

def Device.runs : Device → Target → Bool
  | .cpu compiles, .spirv => compiles
  | .cpu _, .cpuNative => true
  | .gpu compiles _, .spirv => compiles
  | .gpu _ listed, .gpuNative => listed
  | .nvidia, .nvidia => true
  | _, _ => false

def Device.launches (device : Device) (images : List Target) : Bool :=
  images.any device.runs

/-- Some device ran the old library's kernels and finds no image in the new one. -/
def imageLost (old new : List Target) : Bool :=
  Device.all.any fun device => device.launches old && !device.launches new

def subsets : List α → List (List α)
  | [] => [[]]
  | x :: xs => subsets xs ++ (subsets xs).map (x :: ·)

/-- The nonempty target sets, smaller ones first. A library with no image left has
no readable inventory and is outside this space. -/
def targetSets : List (List Target) :=
  let sets := (subsets Target.all).filter (!·.isEmpty)
  [1, 2, 3, 4].flatMap fun size => (sets.filter (·.length = size)).reverse

/-- A launch is lost exactly when a target is removed: the other targets never
replace it on every device. A device client and a host client meet the same
images, so both break. -/
theorem image_lost_iff_target_removed :
    ∀ old ∈ targetSets, ∀ new ∈ targetSets,
      imageLost old new = old.any fun target => !new.contains target := by
  decide +kernel

/-- With SPIR-V kept, only a device without an online compiler loses. -/
theorem online_compiler_keeps_native_devices :
    ∀ old ∈ targetSets, ∀ new ∈ targetSets, .spirv ∈ new → .nvidia ∉ old →
      ∀ device ∈ [Device.cpu true, .gpu true true, .gpu true false],
        device.launches new = true := by
  decide +kernel

/-! ## Specialization constants -/

/-- A member of the constant's struct: its name says which value a client means. -/
inductive Member
  | a | b | c | d
  deriving DecidableEq, Repr

def Member.all : List Member := [.a, .b, .c, .d]

def Member.text : Member → String
  | .a => "a" | .b => "b" | .c => "c" | .d => "d"

/-- `c` is a `long`; the others are 32-bit. -/
def Member.width : Member → Nat
  | .c => 8
  | _ => 4

def alignUp (offset align : Nat) : Nat := (offset + align - 1) / align * align

/-- Each member's offset, and the size of the struct. -/
def layout (members : List Member) : List (Nat × Member) × Nat :=
  let step := fun (state : List (Nat × Member) × Nat) (m : Member) =>
    let offset := alignUp state.2 m.width
    (state.1 ++ [(offset, m)], offset + m.width)
  let placed := members.foldl step ([], 0)
  (placed.1, alignUp placed.2 (members.foldl (fun widest m => max widest m.width) 1))

/-- The client copies its old struct over the constant. The new kernel sees what
the client meant when each member it reads was written at that place, and the copy
is as large as the constant. -/
def constantReads (old new : List Member) : Bool :=
  (layout old).2 == (layout new).2 &&
    (layout new).1.all fun member => (layout old).1.contains member

def memberLists : List (List Member) :=
  Member.all.map (fun m => [m]) ++
    Member.all.flatMap fun first =>
      (Member.all.filter (· != first)).map fun second => [first, second]

/-- A client that sets the constant breaks exactly when its members change: an
added, removed, resized or reordered one. -/
theorem constant_reads_iff_same_members :
    ∀ old ∈ memberLists, ∀ new ∈ memberLists,
      constantReads old new = decide (old = new) := by
  decide +kernel

/-- The image records each member's offset and width, not its name. -/
def constantRecord (members : List Member) : List (Nat × Nat) × Nat :=
  ((layout members).1.map fun (offset, m) => (offset, m.width), (layout members).2)

/-- A constant, or none. `value` is every member's default. -/
abbrev Constant := Option (List Member × Nat)

def constants : List Constant :=
  none :: [0, 1].flatMap fun value => memberLists.map fun members => some (members, value)

def constantText : Constant → String
  | none => "absent"
  | some (members, value) => s!"{"+".intercalate (members.map Member.text)}/{value}"

def constantRemoved : Constant → Constant → Bool
  | some _, none => true
  | _, _ => false

def constantRelaid : Constant → Constant → Bool
  | some (old, _), some (new, _) => !constantReads old new
  | _, _ => false

def constantRecordChanged : Constant → Constant → Bool
  | some (old, _), some (new, _) => constantRecord old != constantRecord new
  | _, _ => false

/-- A client that never sets the constant, a host client too, computes with the
library's default. -/
def defaultChanged : Constant → Constant → Bool
  | some (_, old), some (_, new) => old != new
  | _, _ => false

/-- The value the kernel computes with. -/
def effective (constant : List Member × Nat) (set : Option Nat) : Nat :=
  set.getD constant.2

theorem default_reaches_only_who_does_not_set (old new : List Member × Nat) :
    (∀ v, effective old (some v) = effective new (some v)) ∧
      (effective old none = effective new none ↔ old.2 = new.2) := by
  simp [effective]

/-! ## Device globals -/

inductive GlobalType
  | i32 | f32 | i64 | i32x4
  deriving DecidableEq, Repr

def GlobalType.all : List GlobalType := [.i32, .f32, .i64, .i32x4]

def GlobalType.text : GlobalType → String
  | .i32 => "i32" | .f32 => "f32" | .i64 => "i64" | .i32x4 => "i32x4"

/-- Where a copy to a device global goes. The client's code carries the type and
the scope that it was compiled with. -/
structure Global where
  type : GlobalType
  imageScope : Bool
  deriving DecidableEq, Repr

inductive Place
  | allocation | image
  deriving DecidableEq

def Global.place (g : Global) : Place := if g.imageScope then .image else .allocation

/-- The bytes that the kernel reads after a client wrote `payload`. -/
def globalReads (client library : Global) (payload : Nat) : Option Nat :=
  if client.place = library.place ∧ client.type = library.type then some payload else none

theorem global_reads_iff_same (client library : Global) (payload : Nat) :
    globalReads client library payload = some payload ↔ client = library := by
  cases client with | mk t s => cases library with | mk t' s' =>
  cases s <;> cases s' <;> simp [globalReads, Global.place]

def globals : List (Option Global) :=
  none :: [false, true].flatMap fun scope =>
    GlobalType.all.map fun type => some ⟨type, scope⟩

def globalText : Option Global → String
  | none => "absent"
  | some g => s!"{g.type.text}/{if g.imageScope then "image" else "shared"}"

/-! ## Device functions -/

inductive Scalar
  | i32 | f32
  deriving DecidableEq, Repr

inductive Parameters
  | i32 | f32 | i64 | i32i32 | ptr
  deriving DecidableEq, Repr

def Parameters.all : List Parameters := [.i32, .f32, .i64, .i32i32, .ptr]

def Parameters.text : Parameters → String
  | .i32 => "i32" | .f32 => "f32" | .i64 => "i64" | .i32i32 => "i32,i32" | .ptr => "ptr"

structure DeviceFunction where
  c : Bool
  returned : Scalar
  parameters : Parameters
  deriving DecidableEq, Repr

/-- The symbol: a C++ name encodes the parameters and never the result. -/
def DeviceFunction.symbol (f : DeviceFunction) : Option Parameters :=
  if f.c then none else some f.parameters

inductive Call
  | works | misread | unresolved
  deriving DecidableEq, Repr

/-- An old client's device code calls the function by its symbol. -/
def call (client : DeviceFunction) : Option DeviceFunction → Call
  | none => .unresolved
  | some f =>
    if client.symbol ≠ f.symbol then .unresolved
    else if client.returned = f.returned ∧ client.parameters = f.parameters then .works
    else .misread

theorem call_works_iff_same (client : DeviceFunction) (library : Option DeviceFunction) :
    call client library = .works ↔ library = some client := by
  cases library with
  | none => simp [call]
  | some f =>
    cases client with | mk c r p => cases f with | mk c' r' p' =>
    cases c <;> cases c' <;> cases r <;> cases r' <;> cases p <;> cases p' <;> decide

/-- A C++ function whose parameters change is never misread: the call does not
resolve. -/
theorem mangled_parameters_never_misread (client f : DeviceFunction)
    (mangled : client.c = false) (changed : client.parameters ≠ f.parameters) :
    call client (some f) = .unresolved := by
  cases client with | mk c r p => cases f with | mk c' r' p' =>
  cases c' <;> simp_all [call, DeviceFunction.symbol]

def functions : List (Option DeviceFunction) :=
  none :: [false, true].flatMap fun c =>
    [Scalar.i32, .f32].flatMap fun returned =>
      Parameters.all.map fun parameters => some ⟨c, returned, parameters⟩

def functionText : Option DeviceFunction → String
  | none => "absent"
  | some f => s!"{if f.c then "c" else "cxx"}/{if f.returned = .i32 then "i32" else "f32"}/{f.parameters.text}"

/-! ## Kernel names -/

/-- A name that a client can spell, or a lambda in some function of the library. -/
inductive Kernel
  | named (name : String)
  | unnamed (within : String)
  deriving DecidableEq, Repr

/-- `get_kernel_id<Name>()` in a client. -/
def finds (library : List Kernel) (name : String) : Bool := library.contains (.named name)

def nameLost (old new : List Kernel) : Bool :=
  old.any fun
    | .named name => !finds new name
    | .unnamed _ => false

theorem name_lost_iff (old new : List Kernel) :
    nameLost old new = true ↔ ∃ name, finds old name = true ∧ finds new name = false := by
  simp only [nameLost, List.any_eq_true, finds]
  constructor
  · rintro ⟨kernel, member, lost⟩
    cases kernel with
    | named name => exact ⟨name, by simpa using member, by simpa using lost⟩
    | unnamed _ => cases lost
  · rintro ⟨name, present, absent⟩
    exact ⟨.named name, by simpa using present, by simpa using absent⟩

/-- Adding, removing or renaming a lambda kernel breaks nobody. -/
theorem lambdas_do_not_matter (named old new : List Kernel)
    (unnamedOnly : ∀ kernel ∈ old, ∃ within, kernel = .unnamed within) :
    nameLost (named ++ old) (named ++ new) = false := by
  rw [Bool.eq_false_iff, Ne, name_lost_iff]
  rintro ⟨name, present, absent⟩
  simp only [finds, List.elem_eq_mem, List.mem_append, decide_eq_true_eq,
    decide_eq_false_iff_not, not_or] at present absent
  rcases present with here | here
  · exact absent.1 here
  · obtain ⟨_, impossible⟩ := unnamedOnly _ here
    cases impossible

def nameSets : List (String × List Kernel) :=
  ["none", "first", "second"].flatMap fun within =>
    [("none", []), ("one", ["one"]), ("two", ["two"]), ("one+two", ["one", "two"])].map
      fun (text, names) =>
        (s!"{text}/{within}", names.map Kernel.named ++
          if within = "none" then [] else [Kernel.unnamed within])

/-! ## Launch requirements together with the other edits -/

/-- One kernel with one argument, its requirements and one scalar constant. -/
structure LaunchState where
  wideArgument : Bool
  requirements : SyclLaunch.Case
  wideConstant : Bool
  deriving DecidableEq, Repr

def launchStates : List LaunchState :=
  [false, true].flatMap fun argument =>
    [[], ["fp64"]].flatMap fun aspects =>
      [none, some [8], some [16]].flatMap fun group =>
        [none, some 8, some 16].flatMap fun sub =>
          [false, true].map fun constant => ⟨argument, ⟨aspects, group, sub⟩, constant⟩

def launchText (state : LaunchState) : String :=
  let wide := fun b => if b then "i64" else "i32"
  let size := fun | none => "any" | some (n : Nat) => toString n
  "/".intercalate
    [wide state.wideArgument,
     if state.requirements.aspects.isEmpty then "any" else "fp64",
     size (state.requirements.workGroup.bind List.head?),
     size state.requirements.subGroup, wide state.wideConstant]

/-- Each edit breaks some old launch on its own, whatever the others do. -/
theorem requirements_break_iff (old new : LaunchState) :
    (SyclLaunch.aspectAdded old.requirements new.requirements ||
      SyclLaunch.sizeFixed old.requirements new.requirements) = true ↔
      SyclLaunch.Breaks old.requirements.requirements new.requirements.requirements :=
  SyclLaunch.bits_decide_break old.requirements new.requirements

/-! ## The exported space

Every answer is a set of reasons, one bit each. -/

/-- Who can meet a reason. -/
inductive Reach
  /-- Every client whose device the edit excludes, a host client too. -/
  | everyone
  /-- A client that names the device entity. -/
  | device
  /-- Nobody breaks, and results can differ. -/
  | behavior
  /-- Nobody breaks: a fact about the packaging. -/
  | packaging
  /-- Not a consequence: what one kind of evidence shows. -/
  | evidence
  deriving DecidableEq, Repr

def Reach.text : Reach → String
  | .everyone => "everyone" | .device => "device" | .behavior => "behavior"
  | .packaging => "packaging" | .evidence => "evidence"

structure Family where
  name : String
  states : List String
  /-- Bit names from the lowest. -/
  reasons : List (String × Reach)
  bits : Nat → Nat → List Bool

def pairs {α : Type} (states : List α) (answer : α → α → List Bool)
    (old new : Nat) : List Bool :=
  match states[old]?, states[new]? with
  | some o, some n => answer o n
  | _, _ => []

def isSomeAnd {α : Type} : Option α → Option α → (α → α → Bool) → Bool
  | some o, some n, f => f o n
  | _, _, _ => false

def families : List Family :=
  [ ⟨"arguments", argumentLists.map argumentText,
      [("argument", .device), ("recorded", .evidence), ("declared", .evidence)],
      pairs argumentLists fun old new =>
        let o := kernelParams old
        let n := kernelParams new
        [launchBreaks o n, recordedBreak (recorded o) (recorded n),
         old.map Token.declared != new.map Token.declared]⟩,
    ⟨"names", nameSets.map Prod.fst, [("kernel_removed", .device)],
      pairs (nameSets.map Prod.snd) fun old new => [nameLost old new]⟩,
    ⟨"images",
      ["plain", "zstd"].flatMap fun pack =>
        targetSets.map fun set => s!"{"+".intercalate (set.map Target.text)}/{pack}",
      [("target_removed", .everyone), ("repackaged", .packaging)],
      pairs ([false, true].flatMap fun pack => targetSets.map fun set => (set, pack))
        fun old new => [imageLost old.1 new.1, old != new && !imageLost old.1 new.1]⟩,
    ⟨"launch", launchStates.map launchText,
      [("argument", .device), ("aspect", .everyone), ("size", .device), ("constant", .device)],
      pairs launchStates fun old new =>
        [old.wideArgument != new.wideArgument,
         SyclLaunch.aspectAdded old.requirements new.requirements,
         SyclLaunch.sizeFixed old.requirements new.requirements,
         old.wideConstant != new.wideConstant]⟩,
    ⟨"constant", constants.map constantText,
      [("removed", .device), ("members", .device), ("default", .behavior),
       ("recorded", .evidence)],
      pairs constants fun old new =>
        [constantRemoved old new, constantRelaid old new, defaultChanged old new,
         constantRecordChanged old new]⟩,
    ⟨"function", functions.map functionText, [("removed", .device), ("signature", .device)],
      pairs functions fun old new =>
        [(old.map (call · new)) == some .unresolved, (old.map (call · new)) == some .misread]⟩,
    ⟨"global", globals.map globalText,
      [("removed", .device), ("type", .device), ("scope", .device)],
      pairs globals fun old new =>
        [old.isSome && new.isNone, isSomeAnd old new fun o n => o.type != n.type,
         isSomeAnd old new fun o n => o.imageScope != n.imageScope]⟩ ]

def Family.mask (family : Family) (old new : Nat) : Nat :=
  (family.bits old new).foldr (fun bit rest => bit.toNat + 2 * rest) 0

/-- No state differs from itself, in any family. -/
theorem no_edit_no_reason (old : List Token) (constant : Constant) (g : Option Global)
    (f : Option DeviceFunction) :
    launchBreaks (kernelParams old) (kernelParams old) = false ∧
      constantRemoved constant constant = false ∧ defaultChanged constant constant = false ∧
      isSomeAnd g g (fun o n => o.type != n.type) = false ∧
      (f.map (call · f)) ≠ some .misread := by
  refine ⟨unchanged_launch _, ?_, ?_, ?_, ?_⟩
  · cases constant <;> rfl
  · cases constant <;> simp [defaultChanged]
  · cases g <;> simp [isSomeAnd]
  · cases f with
    | none => simp
    | some f => simp [(call_works_iff_same f (some f)).2 rfl]

/-! What the image itself records for the two families with a layout. -/

def argumentRecord (tokens : List Token) : String :=
  " ".intercalate <| (recorded (kernelParams tokens)).map fun
    | some shape => shape.text
    | none => "unread"

def constantRecordText : Constant → String
  | none => ""
  | some (members, _) =>
    let (placed, size) := constantRecord members
    s!"{" ".intercalate (placed.map fun (offset, width) => s!"{width}@{offset}")} of {size}"

theorem space_size :
    families.map (fun family => family.states.length) = [73, 12, 30, 72, 33, 21, 9] := by
  decide +kernel

end AbiLean.SyclDeviceInterface
