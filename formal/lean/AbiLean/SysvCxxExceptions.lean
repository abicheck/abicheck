import AbiLean.HiddenContracts

/- This fixture has one typed handler, one catch-all, and one cleanup hook.
   The hook can be absent or run on either side of the throw boundary. -/
namespace AbiLean.SysvCxxExceptions

open AbiLean.HiddenContracts

inductive Phase
  | omitted | beforeThrow | duringUnwind
  deriving DecidableEq

inductive Probe
  | typedCatch | cleanupPhase | handlerCount
  deriving DecidableEq

abbrev Variant := Bool × Phase
abbrev Edit := Variant × Variant

def phaseNumber : Phase → Nat
  | .omitted => 0
  | .beforeThrow => 1
  | .duringUnwind => 2

def value : Probe → Variant → Nat
  | .typedCatch, v => if v.1 then 17 else 0
  | .cleanupPhase, v => phaseNumber v.2
  | .handlerCount, _ => 1

def variants : List Variant :=
  [.omitted, .beforeThrow, .duringUnwind].flatMap fun phase => [(false, phase), (true, phase)]

def edits : List Edit := variants.flatMap fun old => variants.map fun new => (old, new)

theorem enumeration_complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨⟨oc, op⟩, ⟨nc, np⟩⟩
  cases oc <;> cases op <;> cases nc <;> cases np <;> decide

theorem enumeration_unique : edits.Nodup := by decide

def observe (probes : List Probe) (e : Edit) : List (Nat × Nat) :=
  probes.map fun probe => (value probe e.1, value probe e.2)

def broken (e : Edit) : Bool := e.1 != e.2

theorem counts :
    (edits.filter broken).length = 30 ∧ (edits.filter (fun e => !broken e)).length = 6 := by
  decide

def schedule : List Probe := [.typedCatch, .cleanupPhase]

theorem detects : Exact (observe schedule) broken := by
  refine ⟨fun pairs => pairs.any fun (a, b) => a != b, ?_⟩
  intro ⟨⟨oc, op⟩, ⟨nc, np⟩⟩
  cases oc <;> cases op <;> cases nc <;> cases np <;> rfl

def released : Variant := (true, .duringUnwind)

theorem needs_catch (probes : List Probe) (missing : .typedCatch ∉ probes) :
    ¬ Exact (observe probes) broken := by
  intro exactness
  have same : observe probes (released, released) =
      observe probes (released, (false, .duringUnwind)) := by
    apply List.map_congr_left
    intro q member
    cases q with
    | typedCatch => exact False.elim (missing member)
    | cleanupPhase | handlerCount => rfl
  cases exactness.same_label (released, released) (released, (false, .duringUnwind)) same

theorem needs_phase (probes : List Probe) (missing : .cleanupPhase ∉ probes) :
    ¬ Exact (observe probes) broken := by
  intro exactness
  have same : observe probes (released, released) =
      observe probes (released, (true, .beforeThrow)) := by
    apply List.map_congr_left
    intro q member
    cases q with
    | cleanupPhase => exact False.elim (missing member)
    | typedCatch | handlerCount => rfl
  cases exactness.same_label (released, released) (released, (true, .beforeThrow)) same

theorem minimum (probes : List Probe) (exactness : Exact (observe probes) broken) :
    schedule.length ≤ probes.length := by
  cases probes with
  | nil => exact False.elim (needs_catch [] (by simp) exactness)
  | cons head rest =>
    cases rest with
    | nil =>
      cases head with
      | typedCatch => exact False.elim (needs_phase [.typedCatch] (by decide) exactness)
      | cleanupPhase => exact False.elim (needs_catch [.cleanupPhase] (by decide) exactness)
      | handlerCount => exact False.elim (needs_catch [.handlerCount] (by decide) exactness)
    | cons _ _ => simp [schedule]

def label (v : Variant) : String :=
  (if v.1 then "typed-" else "fallback-") ++
    match v.2 with
    | .omitted => "omitted"
    | .beforeThrow => "before-throw"
    | .duringUnwind => "during-unwind"

end AbiLean.SysvCxxExceptions

namespace AbiLean.SysvCxxBaseCatches

open AbiLean.HiddenContracts

inductive Access
  | pub | prot | priv
  deriving DecidableEq

abbrev Edit := Access × Access

def allAccess : List Access := [.pub, .prot, .priv]

def edits : List Edit := allAccess.flatMap fun old => allAccess.map fun new => (old, new)

theorem complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem unique : edits.Nodup := by decide

def label : Access → String
  | .pub => "public"
  | .prot => "protected"
  | .priv => "private"

def value (access : Access) : Nat := if access = .pub then 17 else 0

def rank : Access → Nat
  | .pub => 0
  | .prot => 1
  | .priv => 2

def lost (e : Edit) : Bool := e.1 == .pub && e.2 != .pub

def narrowed (e : Edit) : Bool := rank e.1 < rank e.2

/-- The exported descriptor stores the public bit. L2 has the full access
    spelling, so a narrower finding needs its operands to identify the loss. -/
def runtimeDescriptor (e : Edit) : Bool × Bool := (e.1 == .pub, e.2 == .pub)

def headerFinding (e : Edit) : Option Edit := if narrowed e then some e else none

theorem descriptor_exact : Exact runtimeDescriptor lost :=
  ⟨fun (o, n) => o && !n, by
    intro ⟨o, n⟩
    cases o <;> cases n <;> rfl⟩

theorem header_finding_exact : Exact headerFinding lost :=
  ⟨fun f => f.any lost, by
    intro ⟨o, n⟩
    cases o <;> cases n <;> rfl⟩

def observe (schedule : List Unit) (e : Edit) : List (Nat × Nat) :=
  schedule.map fun _ => (value e.1, value e.2)

theorem handler_exact : Exact (observe [()]) lost := by
  refine ⟨fun observations => observations.any fun (o, n) => o > 0 && n == 0, ?_⟩
  intro ⟨o, n⟩
  cases o <;> cases n <;> rfl

theorem handler_minimum (schedule : List Unit) (exactness : Exact (observe schedule) lost) :
    1 ≤ schedule.length := by
  cases schedule with
  | nil => cases exactness.same_label (.pub, .pub) (.pub, .priv) rfl
  | cons _ _ => simp

end AbiLean.SysvCxxBaseCatches

namespace AbiLean.SysvCxxRethrows

open AbiLean.HiddenContracts

/-- Replacement payload and whether the inner scope exits during unwinding.
    The outer destructor runs during unwinding and follows the inner one. -/
abbrev Variant := Bool × Bool
abbrev Edit := Variant × Variant

inductive Probe
  | payload | innerPhase
  deriving DecidableEq

def variants : List Variant := [(false, false), (false, true), (true, false), (true, true)]
def edits : List Edit := variants.flatMap fun old => variants.map fun new => (old, new)

theorem enumeration_complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨⟨r, u⟩, ⟨r', u'⟩⟩
  cases r <;> cases u <;> cases r' <;> cases u' <;> decide

theorem enumeration_unique : edits.Nodup := by decide

def value : Probe → Variant → Nat
  | .payload, v => if v.1 then 29 else 17
  | .innerPhase, v => if v.2 then 2 else 1

def observe (probes : List Probe) (e : Edit) : List (Nat × Nat) :=
  probes.map fun probe => (value probe e.1, value probe e.2)

def broken (e : Edit) : Bool := e.1 != e.2

def schedule : List Probe := [.payload, .innerPhase]

theorem distinguishes : Exact (observe schedule) broken := by
  refine ⟨fun pairs => pairs.any fun (a, b) => a != b, ?_⟩
  intro ⟨⟨r, u⟩, ⟨r', u'⟩⟩
  cases r <;> cases u <;> cases r' <;> cases u' <;> rfl

/-- Source replay identifies the escaping payload and the inner guard's phase. -/
def sourceObservation (v : Variant) : Nat × Nat :=
  (value .payload v, value .innerPhase v)

theorem source_pair_distinguishes :
    Exact (fun e : Edit => (sourceObservation e.1, sourceObservation e.2)) broken := by
  refine ⟨fun (old, new) => old != new, ?_⟩
  rintro ⟨⟨r, u⟩, ⟨r', u'⟩⟩
  cases r <;> cases u <;> cases r' <;> cases u' <;> rfl

/-- The exposed function and type declarations are identical in all variants. -/
theorem public_view_insufficient : ¬ Exact (fun _ : Edit => ()) broken := by
  intro h
  cases h.same_label ((false, true), (false, true)) ((false, true), (true, true)) rfl

theorem minimum (probes : List Probe) (h : Exact (observe probes) broken) :
    schedule.length ≤ probes.length := by
  cases probes with
  | nil => cases h.same_label ((false, true), (false, true)) ((false, true), (true, true)) rfl
  | cons p tail =>
    cases tail with
    | nil =>
      cases p with
      | payload =>
        cases h.same_label ((false, true), (false, true)) ((false, true), (false, false)) rfl
      | innerPhase =>
        cases h.same_label ((false, true), (false, true)) ((false, true), (true, true)) rfl
    | cons _ _ => simp [schedule]

def label (v : Variant) : String :=
  (if v.1 then "replacement-" else "original-") ++ (if v.2 then "during" else "before")

end AbiLean.SysvCxxRethrows

namespace AbiLean.SysvCxxExceptionRetention

open AbiLean.HiddenContracts

/-- Each bit says whether the DSO still owns the exception after the last
    client copy is dropped. An explicit drain destroys any retained object. -/
abbrev Variant := Bool × Bool
abbrev Edit := Variant × Variant

def variants : List Variant := [(false, false), (false, true), (true, false), (true, true)]
def edits : List Edit := variants.flatMap fun old => variants.map fun new => (old, new)

theorem enumeration_complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem enumeration_unique : edits.Nodup := by decide

/-- False selects slot 0, true selects slot 1. -/
def retained (selector : Bool) (v : Variant) : Bool := if selector then v.2 else v.1

def observe (schedule : List Bool) (e : Edit) : List (Bool × Bool) :=
  schedule.map fun i => (retained i e.1, retained i e.2)

def broken (e : Edit) : Bool := e.1 != e.2

def schedule : List Bool := [false, true]

theorem distinguishes : Exact (observe schedule) broken := by
  refine ⟨fun values => values.any fun (old, new) => old != new, ?_⟩
  intro ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> rfl

/-- The two exported declarations and the exception type are fixed. -/
theorem public_view_insufficient : ¬ Exact (fun _ : Edit => ()) broken := by
  intro h
  cases h.same_label ((false, false), (false, false)) ((false, false), (false, true)) rfl

theorem minimum (probes : List Bool) (h : Exact (observe probes) broken) :
    schedule.length ≤ probes.length := by
  cases probes with
  | nil => cases h.same_label ((false, false), (false, false)) ((false, false), (false, true)) rfl
  | cons i rest =>
    cases rest with
    | nil =>
      cases i with
      | false =>
        cases h.same_label ((false, false), (false, false)) ((false, false), (false, true)) rfl
      | true =>
        cases h.same_label ((false, false), (false, false)) ((false, false), (true, false)) rfl
    | cons _ _ => simp [schedule]

def label (v : Variant) : String := s!"retain-{v.1.toNat}{v.2.toNat}"

end AbiLean.SysvCxxExceptionRetention

namespace AbiLean.SysvCxxExceptionDestructionThread

open AbiLean.HiddenContracts

inductive Variant
  | workerDrop | workerDrain | mainDrain
  deriving DecidableEq

abbrev Edit := Variant × Variant

def variants : List Variant := [.workerDrop, .workerDrain, .mainDrain]
def edits : List Edit := variants.flatMap fun old => variants.map fun new => (old, new)

theorem enumeration_complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem enumeration_unique : edits.Nodup := by decide

/-- Ownership is judged by the thread that runs the destructor. The phase
    is retained in the native trace as an audit of the handoff protocol. -/
def thread : Variant → Nat
  | .workerDrop | .workerDrain => 1
  | .mainDrain => 2

def phase : Variant → Nat
  | .workerDrop => 1
  | .workerDrain => 2
  | .mainDrain => 3

def broken (e : Edit) : Bool := thread e.1 != thread e.2

def observe (schedule : List Unit) (e : Edit) : List (Nat × Nat) :=
  schedule.map fun _ => (thread e.1, thread e.2)

theorem one_observation_suffices : Exact (observe [()]) broken :=
  ⟨fun values => values.any fun (old, new) => old != new, by intro e; simp [observe, broken]⟩

theorem minimum (probes : List Unit) (h : Exact (observe probes) broken) :
    1 ≤ probes.length := by
  cases probes with
  | nil => cases h.same_label (.workerDrop, .workerDrop) (.workerDrop, .mainDrain) rfl
  | cons _ _ => simp

theorem public_view_insufficient : ¬ Exact (fun _ : Edit => ()) broken := by
  intro h
  cases h.same_label (.workerDrop, .workerDrain) (.workerDrop, .mainDrain) rfl

theorem drain_within_worker_compatible :
    broken (.workerDrop, .workerDrain) = false ∧ phase .workerDrop ≠ phase .workerDrain := by
  decide

def label : Variant → String
  | .workerDrop => "worker-drop"
  | .workerDrain => "worker-drain"
  | .mainDrain => "main-drain"

end AbiLean.SysvCxxExceptionDestructionThread

namespace AbiLean.SysvCxxExceptionProviderUnload

open AbiLean.HiddenContracts

inductive Variant
  | unload | keepHandle | nodelete
  deriving DecidableEq

abbrev Edit := Variant × Variant

def variants : List Variant := [.unload, .keepHandle, .nodelete]
def edits : List Edit := variants.flatMap fun old => variants.map fun new => (old, new)

theorem enumeration_complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem enumeration_unique : edits.Nodup := by decide

def resident : Variant → Bool
  | .unload => false
  | .keepHandle | .nodelete => true

/-- A release with the promise is incompatible with a provider that loses
    it. A replacement that adds the promise keeps the old contract. -/
def lost (e : Edit) : Bool := resident e.1 && !resident e.2

def observe (schedule : List Unit) (e : Edit) : List (Bool × Bool) :=
  schedule.map fun _ => (resident e.1, resident e.2)

theorem one_observation_suffices : Exact (observe [()]) lost :=
  ⟨fun values => values.any fun (old, new) => old && !new, by intro e; simp [observe, lost]⟩

theorem minimum (probes : List Unit) (h : Exact (observe probes) lost) :
    1 ≤ probes.length := by
  cases probes with
  | nil => cases h.same_label (.nodelete, .keepHandle) (.nodelete, .unload) rfl
  | cons _ _ => simp

theorem public_view_insufficient : ¬ Exact (fun _ : Edit => ()) lost := by
  intro h
  cases h.same_label (.nodelete, .keepHandle) (.nodelete, .unload) rfl

/-- With a resident provider the guarded reset observes one destructor.
    With an unloaded provider the client exits without testing that reset. -/
def resetPerformed (v : Variant) : Bool := resident v

def label : Variant → String
  | .unload => "unload"
  | .keepHandle => "keep-handle"
  | .nodelete => "nodelete"

end AbiLean.SysvCxxExceptionProviderUnload

namespace AbiLean.SysvCxxDiamondCatches

open AbiLean.HiddenContracts

/-- The two arms always inherit Failure publicly. The bits are the
    virtuality of those edges, left first. The branches of Raised are fixed,
    public, and nonvirtual. -/
abbrev Variant := Bool × Bool
abbrev Edit := Variant × Variant

def variants : List Variant := [(false, false), (false, true), (true, false), (true, true)]
def edits : List Edit := variants.flatMap fun old => variants.map fun new => (old, new)

theorem enumeration_complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem enumeration_unique : edits.Nodup := by decide

/-- Two virtual paths coalesce into one public base subobject. A
    nonvirtual path introduces a distinct subobject in this diamond. -/
def unambiguous (v : Variant) : Bool := v.1 && v.2

def lost (e : Edit) : Bool := unambiguous e.1 && !unambiguous e.2

def handlerValue (v : Variant) : Nat := if unambiguous v then 17 else 0

def observe (edges : List Bool) (e : Edit) : List (Bool × Bool) :=
  edges.map fun right => if right then (e.1.2, e.2.2) else (e.1.1, e.2.1)

def schedule : List Bool := [false, true]

theorem header_exact : Exact (observe schedule) lost := by
  refine ⟨fun pairs => pairs.all Prod.fst && !(pairs.all Prod.snd), ?_⟩
  intro ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> rfl

theorem minimum (edges : List Bool) (h : Exact (observe edges) lost) :
    schedule.length ≤ edges.length := by
  cases edges with
  | nil => cases h.same_label ((true, true), (true, true)) ((true, true), (true, false)) rfl
  | cons i rest =>
    cases rest with
    | nil =>
      cases i with
      | false =>
        cases h.same_label ((true, true), (true, true)) ((true, true), (true, false)) rfl
      | true =>
        cases h.same_label ((true, true), (true, true)) ((true, true), (false, true)) rfl
    | cons _ _ => simp [schedule]

theorem handler_exact : Exact (fun e : Edit => (handlerValue e.1, handlerValue e.2)) lost := by
  refine ⟨fun (old, new) => old == 17 && new == 0, ?_⟩
  intro ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> rfl

def label (v : Variant) : String := s!"diamond-{v.1.toNat}{v.2.toNat}"

end AbiLean.SysvCxxDiamondCatches

namespace AbiLean.SysvCxxDiamondAccessCatches

open AbiLean.HiddenContracts

/-- Both arms share the virtual Failure subobject. Each bit is true for a
    public path and false for a protected path through that arm. -/
abbrev Variant := Bool × Bool
abbrev Edit := Variant × Variant

def variants : List Variant := [(false, false), (false, true), (true, false), (true, true)]
def edits : List Edit := variants.flatMap fun old => variants.map fun new => (old, new)

theorem enumeration_complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem enumeration_unique : edits.Nodup := by decide

def publicPath (v : Variant) : Bool := v.1 || v.2

def lost (e : Edit) : Bool := publicPath e.1 && !publicPath e.2

def handlerValue (v : Variant) : Nat := if publicPath v then 17 else 0

def observe (edges : List Bool) (e : Edit) : List (Bool × Bool) :=
  edges.map fun right => if right then (e.1.2, e.2.2) else (e.1.1, e.2.1)

def schedule : List Bool := [false, true]

theorem header_exact : Exact (observe schedule) lost := by
  refine ⟨fun pairs => pairs.any Prod.fst && !(pairs.any Prod.snd), ?_⟩
  intro ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> rfl

theorem minimum (edges : List Bool) (h : Exact (observe edges) lost) :
    schedule.length ≤ edges.length := by
  cases edges with
  | nil => cases h.same_label ((true, true), (true, false)) ((true, true), (false, false)) rfl
  | cons i rest =>
    cases rest with
    | nil =>
      cases i with
      | false =>
        cases h.same_label ((true, true), (false, true)) ((true, true), (false, false)) rfl
      | true =>
        cases h.same_label ((true, true), (true, false)) ((true, true), (false, false)) rfl
    | cons _ _ => simp [schedule]

theorem handler_exact : Exact (fun e : Edit => (handlerValue e.1, handlerValue e.2)) lost := by
  refine ⟨fun (old, new) => old == 17 && new == 0, ?_⟩
  intro ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> rfl

def label (v : Variant) : String := s!"access-{v.1.toNat}{v.2.toNat}"

end AbiLean.SysvCxxDiamondAccessCatches
