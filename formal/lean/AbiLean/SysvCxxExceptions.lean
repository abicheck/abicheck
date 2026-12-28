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
