import AbiLean.SysvCxxVttLifetime

namespace AbiLean.SysvCxxSecondaryDestructors

open AbiLean.HiddenContracts
open AbiLean.SysvCxxVttLifetime (Profile Edit edits basis broken named)

inductive Slot
  | complete | deleting
  deriving DecidableEq

inductive Adjustment
  | fixed (offset : Nat)
  | virtualLookup (displacement : Int)

def acceptsAnchor (kind : Adjustment) (offsetToTop : Nat) (exactPair : Bool) : Bool :=
  exactPair && match kind with
  | .fixed offset => offset == offsetToTop
  | .virtualLookup _ => true

theorem virtual_anchor_requires_pair (lookup : Int) (offsetToTop : Nat) (exactPair : Bool) :
    acceptsAnchor (.virtualLookup lookup) offsetToTop exactPair = exactPair := by
  simp [acceptsAnchor]

theorem fixed_anchor_requires_matching_offset (expected observed : Nat) (h : expected ≠ observed) :
    acceptsAnchor (.fixed expected) observed true = false := by
  simp [acceptsAnchor, h]

def selected (p : Profile) : Slot → Bool
  | .complete => p.1
  | .deleting => p.2

/-- A true profile bit hides that thunk. The table slot can still call it. -/
def lookup (qs : List Slot) (p : Profile) : List Bool :=
  qs.map fun q => !(selected p q)

def lost (p : Profile) : Bool := p.1 || p.2

def schedule : List Slot := [.complete, .deleting]

theorem loader_sufficient : Exact (lookup schedule) lost := by
  refine ⟨fun found => found.any Bool.not, ?_⟩
  rintro ⟨c, d⟩
  cases c <;> cases d <;> rfl

private def isolated : Slot → Profile
  | .complete => (true, false)
  | .deleting => (false, true)

theorem loader_requires (qs : List Slot) (q : Slot)
    (exact : Exact (lookup qs) lost) : q ∈ qs := by
  apply Classical.byContradiction
  intro missing
  have equal : lookup qs (false, false) = lookup qs (isolated q) := by
    apply List.map_congr_left
    intro r member
    have distinct : q ≠ r := fun eq => missing (eq ▸ member)
    cases q <;> cases r <;> simp_all [selected, isolated]
  have same := exact.same_label (false, false) (isolated q) equal
  cases q <;> cases same

theorem minimum_loader (qs : List Slot) (exact : Exact (lookup qs) lost) :
    schedule.length ≤ qs.length :=
  PackIndexing.required_length _ _ (by decide) fun q _ => loader_requires qs q exact

inductive Probe
  | secondaryComplete | secondaryDeleting | primaryDeleting
  deriving DecidableEq

def event (virtual : Bool) (p : Profile) : Probe → Nat
  | .secondaryComplete =>
    if virtual then (if p.1 then 5312 else 312) else (if p.1 then 5321 else 321)
  | .secondaryDeleting =>
    if virtual then (if p.2 then 63124 else 3124) else (if p.2 then 63214 else 3214)
  | .primaryDeleting => if virtual then 3124 else 3214

def trace (virtual : Bool) (p : Profile) : List Nat :=
  [.secondaryComplete, .secondaryDeleting, .primaryDeleting].map (event virtual p)

def observe (virtual : Bool) (qs : List Probe) (e : Edit) :=
  qs.map fun q => (event virtual e.1 q, event virtual e.2 q)

def replaySchedule : List Probe := [.secondaryComplete, .secondaryDeleting]

theorem replay_sufficient (virtual : Bool) : Exact (observe virtual replaySchedule) broken := by
  refine ⟨fun xs => xs.any fun (a, b) => a != b, ?_⟩
  rintro ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases virtual <;> cases a <;> cases b <;> cases c <;> cases d <;> rfl

private def isolatedProbe : Probe → Profile
  | .secondaryComplete => (true, false)
  | .secondaryDeleting => (false, true)
  | .primaryDeleting => (false, false)

theorem replay_requires (virtual : Bool) (qs : List Probe) (q : Probe) (active : q ∈ replaySchedule)
    (exact : Exact (observe virtual qs) broken) : q ∈ qs := by
  apply Classical.byContradiction
  intro missing
  have damage : broken ((false, false), isolatedProbe q) = true := by
    cases q <;> simp_all [replaySchedule, broken, isolatedProbe]
  have equal : observe virtual qs ((false, false), (false, false)) =
      observe virtual qs ((false, false), isolatedProbe q) := by
    apply List.map_congr_left
    intro r member
    have distinct : q ≠ r := fun eq => missing (eq ▸ member)
    cases q <;> cases r <;> simp_all [event, isolatedProbe]
  have same := exact.same_label _ _ equal
  rw [damage] at same
  contradiction

theorem minimum_replay (virtual : Bool) (qs : List Probe) (exact : Exact (observe virtual qs) broken) :
    replaySchedule.length ≤ qs.length :=
  PackIndexing.required_length _ _ (by decide) fun q h => replay_requires virtual qs q h exact

/-- Export names and the declared class shape agree across this slot-only edit. -/
def declaredSurface (_ : Edit) : Unit := ()

theorem declarations_insufficient : ¬ Exact declaredSurface broken := by
  intro h
  cases h.same_label ((false, false), (false, false)) ((false, false), (true, false)) rfl

inductive Replacement
  | original | equivalent | alternate

def changedTarget : Replacement → Bool
  | .original => false
  | _ => true

def changedTrace : Replacement → Bool
  | .alternate => true
  | _ => false

theorem changed_trace_requires_slot_change (r : Replacement)
    (observed : changedTrace r = true) : changedTarget r = true := by
  cases r <;> simp_all [changedTrace, changedTarget]

theorem changed_target_insufficient : ¬ Exact changedTarget changedTrace := by
  intro h
  cases h.same_label .equivalent .alternate rfl

/-- The leading accumulator update in the modeled replacement route. -/
def entryEffect (slot : Slot) : Replacement → Option Nat
  | .alternate => some (if slot == .complete then 5 else 6)
  | _ => none

theorem entry_effect_distinguishes (slot : Slot) :
    Exact (entryEffect slot) changedTrace := by
  refine ⟨Option.isSome, ?_⟩
  intro replacement
  cases slot <;> cases replacement <;> rfl

theorem enumeration (e : Edit) : e ∈ edits :=
  AbiLean.SysvCxxVttLifetime.enumeration e

theorem basis_covers (e : Edit) : named e ∈ basis.map named :=
  AbiLean.SysvCxxVttLifetime.basis_covers e

theorem minimum_comparisons (selected : List Edit)
    (covers : ∀ e ∈ edits, named e ∈ selected.map named) : 9 ≤ selected.length :=
  AbiLean.SysvCxxVttLifetime.minimum_comparisons selected covers

namespace Vcall

open AbiLean.SysvCxxVttLifetime (scalarBasis direction)

abbrev Edit := Bool × Bool

def profiles : List Bool := [false, true]
def edits : List Edit := profiles.flatMap fun old => profiles.map fun next => (old, next)
def named (e : Edit) := direction e.1 e.2
def changed (e : Edit) : Bool := e.1 != e.2

def word (adjusted : Bool) : Int := if adjusted then 8 else -8

/-- The old client passes the R subobject of the first of two live D objects.
    Both thunks load from the same vcall word and receive D at byte 0 or 16. -/
def receiver (adjusted : Bool) : Nat :=
  if 8 + word adjusted == 0 then 1 else 2

def trace (adjusted : Bool) : List Nat := [receiver adjusted, receiver adjusted]

def observes (slots : List Slot) (edit : Edit) : List (Nat × Nat) :=
  slots.map fun _ => (receiver edit.1, receiver edit.2)

theorem enumeration (e : Edit) : e ∈ edits := by
  rcases e with ⟨a, b⟩
  cases a <;> cases b <;> decide

theorem unique : edits.Nodup := by decide

/-- For a verified thunk, the loaded adjustment is added directly to the
    secondary receiver. A stable offset-to-top fixes the complete-object
    address independently of the adjustment word. -/
theorem incorrect_verified_receiver (secondary offsetToTop oldWord newWord : Int)
    (oldCorrect : oldWord = offsetToTop) (replacementDiffers : newWord ≠ oldWord) :
    secondary + newWord ≠ secondary + offsetToTop := by
  omega

/-- The static finding certifies a correct release receiver that the
    replacement displaces. A release already using another receiver does
    not satisfy that premise. -/
def certifiedReceiverBreak (e : Edit) : Bool := !e.1 && e.2

theorem both_verified_words_suffice :
    Exact (fun e : Edit => (word e.1, word e.2)) certifiedReceiverBreak := by
  refine ⟨fun pair => pair.1 == -8 && pair.2 != -8, ?_⟩
  rintro ⟨old, new⟩
  cases old <;> cases new <;> rfl

theorem release_word_alone_insufficient :
    ¬ Exact (fun e : Edit => word e.1) certifiedReceiverBreak := by
  intro h
  cases h.same_label (false, false) (false, true) rfl

theorem replacement_word_alone_insufficient :
    ¬ Exact (fun e : Edit => word e.2) certifiedReceiverBreak := by
  intro h
  cases h.same_label (false, true) (true, true) rfl

theorem declared_slots_insufficient : ¬ Exact (fun _ : Edit => ()) changed := by
  intro h
  cases h.same_label (false, false) (false, true) rfl

theorem either_route_sufficient (slot : Slot) : Exact (observes [slot]) changed := by
  refine ⟨fun pairs => pairs.any fun (a, b) => a != b, ?_⟩
  rintro ⟨a, b⟩
  cases a <;> cases b <;> rfl

theorem minimum_replay (slots : List Slot) (h : Exact (observes slots) changed) :
    1 ≤ slots.length := by
  cases slots with
  | nil => cases h.same_label (false, false) (false, true) rfl
  | cons slot rest => simp

theorem basis_covers (e : Edit) : named e ∈ scalarBasis.map named := by
  rcases e with ⟨a, b⟩
  cases a <;> cases b <;> decide

theorem minimum_comparisons (selected : List Edit)
    (covers : ∀ e ∈ edits, named e ∈ selected.map named) : 3 ≤ selected.length := by
  have distinct : (scalarBasis.map named).Nodup := by decide
  have subset : scalarBasis.map named ⊆ selected.map named := by
    intro k member
    obtain ⟨e, _, rfl⟩ := List.mem_map.mp member
    exact covers e (enumeration e)
  simpa [scalarBasis] using PackIndexing.required_length _ _ distinct subset

end Vcall

namespace MethodVcall

open Vcall (changed)
open AbiLean.SysvCxxVttLifetime (scalarBasis)

def word (adjusted : Bool) : Int := if adjusted then 8 else -16

/-- A secondary base at byte 16 receives the same call on both artifacts.
    The adjusted receiver is the first or second 24-byte live object. -/
def token (adjusted : Bool) : Nat := if 16 + word adjusted == 0 then 101 else 202

def observe (run : Bool) (e : Vcall.Edit) : List (Nat × Nat) :=
  if run then [(token e.1, token e.2)] else []

theorem replay_sufficient : Exact (observe true) changed := by
  refine ⟨fun xs => xs.any fun (a, b) => a != b, ?_⟩
  rintro ⟨a, b⟩
  cases a <;> cases b <;> rfl

theorem replay_required (run : Bool) (h : Exact (observe run) changed) : run = true := by
  cases run
  · cases h.same_label (false, false) (false, true) rfl
  · rfl

/-- The declared surface and slot names allow neither receiver to be ruled out. -/
theorem declared_slots_insufficient : ¬ Exact (fun _ : Vcall.Edit => ()) changed :=
  Vcall.declared_slots_insufficient

theorem enumeration (e : Vcall.Edit) : e ∈ Vcall.edits := Vcall.enumeration e
theorem unique : Vcall.edits.Nodup := Vcall.unique

theorem basis_covers (e : Vcall.Edit) : Vcall.named e ∈ scalarBasis.map Vcall.named :=
  Vcall.basis_covers e

theorem minimum_comparisons (selected : List Vcall.Edit)
    (covers : ∀ e ∈ Vcall.edits, Vcall.named e ∈ selected.map Vcall.named) :
    3 ≤ selected.length :=
  Vcall.minimum_comparisons selected covers

end MethodVcall

namespace CovariantResult

open Vcall (changed)
open AbiLean.SysvCxxVttLifetime (scalarBasis)

inductive Probe
  | value | nullReturn
  deriving DecidableEq

def word (adjusted : Bool) : Nat := if adjusted then 48 else 16

/-- A verified result thunk checks null before reading the adjustment word. -/
def adjustedResult (address : Option Nat) (offset : Nat) : Option Nat :=
  address.map fun base => base + offset

theorem verified_result_preserves_null (offset : Nat) :
    adjustedResult none offset = none := rfl

/-- Stable secondary-table geometry determines the result pointer expected by
    the virtual-base conversion. A different loaded word displaces it. -/
theorem incorrect_nonnull_result (address expected loaded : Nat) (mismatch : loaded ≠ expected) :
    adjustedResult (some address) loaded ≠ adjustedResult (some address) expected := by
  simp [adjustedResult, mismatch]

theorem verified_result_words_suffice :
    Exact (fun e : Vcall.Edit => (word e.1, word e.2)) (fun e => !e.1 && e.2) := by
  refine ⟨fun pair => pair.1 == 16 && pair.2 != 16, ?_⟩
  rintro ⟨old, new⟩
  cases old <;> cases new <;> rfl

/-- The result's two live Token subobjects are 32 bytes apart.
    The thunk must also preserve null before reading either adjustment. -/
def event (adjusted : Bool) : Probe → Nat
  | .value => if word adjusted == 16 then 101 else 202
  | .nullReturn => 1

def trace (adjusted : Bool) : List Nat :=
  [.value, .nullReturn].map (event adjusted)

def observe (routes : List Probe) (e : Vcall.Edit) : List (Nat × Nat) :=
  routes.map fun p => (event e.1 p, event e.2 p)

theorem value_sufficient : Exact (observe [.value]) changed := by
  refine ⟨fun xs => xs.any fun (a, b) => a != b, ?_⟩
  rintro ⟨a, b⟩
  cases a <;> cases b <;> rfl

theorem value_required (routes : List Probe) (h : Exact (observe routes) changed) :
    .value ∈ routes := by
  apply Classical.byContradiction
  intro missing
  have equal : observe routes (false, false) = observe routes (false, true) := by
    apply List.map_congr_left
    intro route member
    cases route with
    | value => exact (missing member).elim
    | nullReturn => rfl
  cases h.same_label (false, false) (false, true) equal

theorem minimum_replay (routes : List Probe) (h : Exact (observe routes) changed) :
    1 ≤ routes.length := by
  have member := value_required routes h
  cases routes with
  | nil => cases member
  | cons head rest => simp

theorem declared_slots_insufficient : ¬ Exact (fun _ : Vcall.Edit => ()) changed :=
  Vcall.declared_slots_insufficient

theorem enumeration (e : Vcall.Edit) : e ∈ Vcall.edits := Vcall.enumeration e
theorem unique : Vcall.edits.Nodup := Vcall.unique

theorem basis_covers (e : Vcall.Edit) : Vcall.named e ∈ scalarBasis.map Vcall.named :=
  Vcall.basis_covers e

theorem minimum_comparisons (selected : List Vcall.Edit)
    (covers : ∀ e ∈ Vcall.edits, Vcall.named e ∈ selected.map Vcall.named) :
    3 ≤ selected.length :=
  Vcall.minimum_comparisons selected covers

end CovariantResult

namespace CovariantAdjustments

open AbiLean.SysvCxxVttLifetime (direction)

abbrev Probe := CovariantResult.Probe

/-- The receiver chooses one pair of complete result objects. The result
    adjustment then chooses one of the two live bases belonging to that pair. -/
def event (p : Profile) : Probe → Nat
  | .value => (if p.1 then 200 else 0) + CovariantResult.event p.2 .value
  | .nullReturn => 1

def trace (p : Profile) : List Nat := [.value, .nullReturn].map (event p)

def decode (token : Nat) : Profile := (decide (300 ≤ token), token % 2 == 0)

theorem value_decodes_both (p : Profile) : decode (event p .value) = p := by
  rcases p with ⟨receiver, result⟩
  cases receiver <;> cases result <;> rfl

theorem result_only_trace (adjusted : Bool) :
    trace (false, adjusted) = CovariantResult.trace adjusted := by
  cases adjusted <;> rfl

def observe (probes : List Probe) (e : Edit) : List (Nat × Nat) :=
  probes.map fun probe => (event e.1 probe, event e.2 probe)

theorem value_sufficient : Exact (observe [.value]) broken := by
  refine ⟨fun pairs => pairs.any fun (a, b) => a != b, ?_⟩
  rintro ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> rfl

theorem value_required (probes : List Probe) (h : Exact (observe probes) broken) :
    .value ∈ probes := by
  apply Classical.byContradiction
  intro missing
  have equal :
      observe probes ((false, false), (false, false)) =
      observe probes ((false, false), (true, false)) := by
    apply List.map_congr_left
    intro probe member
    cases probe with
    | value => exact (missing member).elim
    | nullReturn => rfl
  cases h.same_label ((false, false), (false, false)) ((false, false), (true, false)) equal

theorem minimum_replay (probes : List Probe) (h : Exact (observe probes) broken) :
    1 ≤ probes.length := by
  have member := value_required probes h
  cases probes with
  | nil => cases member
  | cons head tail => simp

/-- Unchanged exported names and declarations are shared by all four profiles. -/
theorem declared_slots_insufficient : ¬ Exact (fun _ : Edit => ()) broken :=
  AbiLean.SysvCxxVttLifetime.stripped_target_comparison_insufficient

theorem enumeration (e : Edit) : e ∈ edits :=
  AbiLean.SysvCxxVttLifetime.enumeration e

theorem unique : edits.Nodup := AbiLean.SysvCxxVttLifetime.unique

theorem basis_covers (e : Edit) : named e ∈ basis.map named :=
  AbiLean.SysvCxxVttLifetime.basis_covers e

theorem minimum_comparisons (selected : List Edit)
    (covers : ∀ e ∈ edits, named e ∈ selected.map named) : 9 ≤ selected.length :=
  AbiLean.SysvCxxVttLifetime.minimum_comparisons selected covers

end CovariantAdjustments

namespace LocalCovariantReceiver

open Vcall (changed)
open AbiLean.SysvCxxVttLifetime (scalarBasis)

def word (adjusted : Bool) : Int := if adjusted then 8 else -24

def trace (adjusted : Bool) : List Nat := CovariantAdjustments.trace (adjusted, false)

/-- No word can be assigned to a local covariant thunk without a name
    anchored at its live relocation. A rejected companion is absent evidence. -/
def recovered (named : Bool) (adjusted : Bool) : Option Int :=
  if named then some (word adjusted) else none

def observes (named : Bool) (e : Vcall.Edit) : Option Int × Option Int :=
  (recovered named e.1, recovered named e.2)

theorem verified_names_distinguish : Exact (observes true) changed := by
  refine ⟨fun (a, b) => a != b, ?_⟩
  rintro ⟨a, b⟩
  cases a <;> cases b <;> rfl

theorem missing_names_insufficient : ¬ Exact (observes false) changed := by
  intro h
  cases h.same_label (false, false) (false, true) rfl

theorem enumeration (e : Vcall.Edit) : e ∈ Vcall.edits := Vcall.enumeration e
theorem unique : Vcall.edits.Nodup := Vcall.unique

theorem basis_covers (e : Vcall.Edit) : Vcall.named e ∈ scalarBasis.map Vcall.named :=
  Vcall.basis_covers e

theorem minimum_comparisons (selected : List Vcall.Edit)
    (covers : ∀ e ∈ Vcall.edits, Vcall.named e ∈ selected.map Vcall.named) :
    3 ≤ selected.length :=
  Vcall.minimum_comparisons selected covers

end LocalCovariantReceiver

namespace LocalCovariantResult

open Vcall (changed)
open AbiLean.SysvCxxVttLifetime (scalarBasis)

def trace (adjusted : Bool) : List Nat := CovariantResult.trace adjusted

/-- Pair the local thunk in the same live slot before attributing a result
    vbase word to its return path. Either missing name leaves it unbound. -/
def recovered (oldNamed newNamed : Bool) (e : Vcall.Edit) : Option (Nat × Nat) :=
  if oldNamed && newNamed then some (CovariantResult.word e.1, CovariantResult.word e.2)
  else none

theorem verified_names_distinguish : Exact (recovered true true) changed := by
  refine ⟨fun word => word.any fun (a, b) => a != b, ?_⟩
  rintro ⟨a, b⟩
  cases a <;> cases b <;> rfl

theorem either_missing_name_insufficient (oldNamed newNamed : Bool)
    (unmatched : (oldNamed && newNamed) = false) : ¬ Exact (recovered oldNamed newNamed) changed := by
  intro h
  have equal : recovered oldNamed newNamed (false, false) =
      recovered oldNamed newNamed (false, true) := by
    simp [recovered, unmatched]
  cases h.same_label (false, false) (false, true) equal

theorem enumeration (e : Vcall.Edit) : e ∈ Vcall.edits := Vcall.enumeration e
theorem unique : Vcall.edits.Nodup := Vcall.unique

theorem basis_covers (e : Vcall.Edit) : Vcall.named e ∈ scalarBasis.map Vcall.named :=
  Vcall.basis_covers e

theorem minimum_comparisons (selected : List Vcall.Edit)
    (covers : ∀ e ∈ Vcall.edits, Vcall.named e ∈ selected.map Vcall.named) :
    3 ≤ selected.length :=
  Vcall.minimum_comparisons selected covers

end LocalCovariantResult

namespace LocalCovariantResultRtti

open Vcall (changed)
open AbiLean.SysvCxxVttLifetime (scalarBasis)

def trace (adjusted : Bool) : List Nat := CovariantResult.trace adjusted

/-- A verified name and its live primary-table anchor are needed on
    both sides to compare the selected result's virtual-base word. -/
def recovered (oldAnchored newAnchored : Bool) (e : Vcall.Edit) : Option (Nat × Nat) :=
  LocalCovariantResult.recovered oldAnchored newAnchored e

theorem verified_descriptors_distinguish : Exact (recovered true true) changed :=
  LocalCovariantResult.verified_names_distinguish

theorem unverified_descriptor_insufficient (oldAnchored newAnchored : Bool)
    (unmatched : (oldAnchored && newAnchored) = false) :
    ¬ Exact (recovered oldAnchored newAnchored) changed :=
  LocalCovariantResult.either_missing_name_insufficient oldAnchored newAnchored unmatched

theorem enumeration (e : Vcall.Edit) : e ∈ Vcall.edits := Vcall.enumeration e

theorem basis_covers (e : Vcall.Edit) : Vcall.named e ∈ scalarBasis.map Vcall.named :=
  Vcall.basis_covers e

theorem minimum_comparisons (selected : List Vcall.Edit)
    (covers : ∀ e ∈ Vcall.edits, Vcall.named e ∈ selected.map Vcall.named) :
    3 ≤ selected.length :=
  Vcall.minimum_comparisons selected covers

end LocalCovariantResultRtti


namespace LocalCovariantBaseRtti

open Vcall (changed)
open AbiLean.SysvCxxVttLifetime (scalarBasis)

/-- The result descriptor and the local virtual base named by its live
    relocation must both resolve on each side. The result can use either
    the dynamic symbol table or a verified local symbol. -/
def recovered (oldResult oldBase newResult newBase : Bool) (e : Vcall.Edit) :
    Option (Nat × Nat) :=
  LocalCovariantResultRtti.recovered (oldResult && oldBase) (newResult && newBase) e

theorem verified_anchors_distinguish : Exact (recovered true true true true) changed :=
  LocalCovariantResultRtti.verified_descriptors_distinguish

theorem either_image_lacks_an_anchor (oldResult oldBase newResult newBase : Bool)
    (unmatched : ((oldResult && oldBase) && (newResult && newBase)) = false) :
    ¬ Exact (recovered oldResult oldBase newResult newBase) changed :=
  LocalCovariantResultRtti.unverified_descriptor_insufficient
    (oldResult && oldBase) (newResult && newBase) unmatched

theorem enumeration (e : Vcall.Edit) : e ∈ Vcall.edits := Vcall.enumeration e

theorem basis_covers (e : Vcall.Edit) : Vcall.named e ∈ scalarBasis.map Vcall.named :=
  Vcall.basis_covers e

theorem minimum_comparisons (selected : List Vcall.Edit)
    (covers : ∀ e ∈ Vcall.edits, Vcall.named e ∈ selected.map Vcall.named) :
    3 ≤ selected.length :=
  Vcall.minimum_comparisons selected covers

end LocalCovariantBaseRtti


namespace LocalCovariantLeafRtti

open Vcall (changed)
open AbiLean.SysvCxxVttLifetime (scalarBasis)

/-- In place of an exported base vtable, the live leaf class descriptor and
    its matching type name certify which base the result relocation names. -/
def recovered (oldResult oldLeaf newResult newLeaf : Bool) (e : Vcall.Edit) :
    Option (Nat × Nat) :=
  LocalCovariantBaseRtti.recovered oldResult oldLeaf newResult newLeaf e

theorem verified_leaves_distinguish : Exact (recovered true true true true) changed :=
  LocalCovariantBaseRtti.verified_anchors_distinguish

theorem unmatched_leaf_insufficient (oldResult oldLeaf newResult newLeaf : Bool)
    (unmatched : ((oldResult && oldLeaf) && (newResult && newLeaf)) = false) :
    ¬ Exact (recovered oldResult oldLeaf newResult newLeaf) changed :=
  LocalCovariantBaseRtti.either_image_lacks_an_anchor
    oldResult oldLeaf newResult newLeaf unmatched

theorem enumeration (e : Vcall.Edit) : e ∈ Vcall.edits := Vcall.enumeration e

theorem basis_covers (e : Vcall.Edit) : Vcall.named e ∈ scalarBasis.map Vcall.named :=
  Vcall.basis_covers e

theorem minimum_comparisons (selected : List Vcall.Edit)
    (covers : ∀ e ∈ Vcall.edits, Vcall.named e ∈ selected.map Vcall.named) :
    3 ≤ selected.length :=
  Vcall.minimum_comparisons selected covers

end LocalCovariantLeafRtti


namespace LocalCovariantNonleafRtti

open Vcall (changed)
open AbiLean.SysvCxxVttLifetime (scalarBasis)

/-- Each image must identify the result descriptor and validate the local
    SI or VMI descriptor that names the direct virtual base. The Boolean
    records the conjunction of the live name, shape and direct pointers. -/
def recovered (oldResult oldBase newResult newBase : Bool) (e : Vcall.Edit) :
    Option (Nat × Nat) :=
  LocalCovariantBaseRtti.recovered oldResult oldBase newResult newBase e

theorem verified_descriptors_distinguish : Exact (recovered true true true true) changed :=
  LocalCovariantBaseRtti.verified_anchors_distinguish

theorem unmatched_descriptor_insufficient (oldResult oldBase newResult newBase : Bool)
    (unmatched : ((oldResult && oldBase) && (newResult && newBase)) = false) :
    ¬ Exact (recovered oldResult oldBase newResult newBase) changed :=
  LocalCovariantBaseRtti.either_image_lacks_an_anchor oldResult oldBase newResult newBase unmatched

theorem enumeration (e : Vcall.Edit) : e ∈ Vcall.edits := Vcall.enumeration e

theorem basis_covers (e : Vcall.Edit) : Vcall.named e ∈ scalarBasis.map Vcall.named :=
  Vcall.basis_covers e

theorem minimum_comparisons (selected : List Vcall.Edit)
    (covers : ∀ e ∈ Vcall.edits, Vcall.named e ∈ selected.map Vcall.named) :
    3 ≤ selected.length :=
  Vcall.minimum_comparisons selected covers

end LocalCovariantNonleafRtti


namespace LocalCovariantTableRtti

open Vcall (changed)
open AbiLean.SysvCxxVttLifetime (scalarBasis)

/-- A local primary table must match the live result RTTI on each side.
    Equal verified spans allow the comparison to read the same lookup word. -/
def recovered (oldAnchor newAnchor equalSpan : Bool) (e : Vcall.Edit) :
    Option (Nat × Nat) :=
  LocalCovariantResultRtti.recovered (oldAnchor && equalSpan) newAnchor e

theorem verified_tables_distinguish : Exact (recovered true true true) changed :=
  LocalCovariantResultRtti.verified_descriptors_distinguish

theorem unmatched_table_insufficient (oldAnchor newAnchor equalSpan : Bool)
    (unmatched : ((oldAnchor && equalSpan) && newAnchor) = false) :
    ¬ Exact (recovered oldAnchor newAnchor equalSpan) changed :=
  LocalCovariantResultRtti.unverified_descriptor_insufficient
    (oldAnchor && equalSpan) newAnchor unmatched

theorem enumeration (e : Vcall.Edit) : e ∈ Vcall.edits := Vcall.enumeration e

theorem basis_covers (e : Vcall.Edit) : Vcall.named e ∈ scalarBasis.map Vcall.named :=
  Vcall.basis_covers e

theorem minimum_comparisons (selected : List Vcall.Edit)
    (covers : ∀ e ∈ Vcall.edits, Vcall.named e ∈ selected.map Vcall.named) :
    3 ≤ selected.length :=
  Vcall.minimum_comparisons selected covers

end LocalCovariantTableRtti


namespace UnanchoredCovariantResult

open Vcall (changed)

def basis : List Vcall.Edit := [(false, false), (false, true)]

def observes (e : Vcall.Edit) : List Nat × List Nat :=
  (CovariantResult.trace e.1, CovariantResult.trace e.2)

theorem missing_anchors_insufficient :
    ¬ Exact (LocalCovariantTableRtti.recovered false false false) changed :=
  LocalCovariantTableRtti.unmatched_table_insufficient false false false rfl

theorem client_distinguishes : Exact observes changed := by
  refine ⟨fun (left, right) => left != right, ?_⟩
  rintro ⟨a, b⟩
  cases a <;> cases b <;> rfl

theorem enumeration (e : Vcall.Edit) : e ∈ Vcall.edits := Vcall.enumeration e

theorem basis_covers (e : Vcall.Edit) : changed e ∈ basis.map changed := by
  rcases e with ⟨a, b⟩
  cases a <;> cases b <;> decide

theorem minimum_comparisons (selected : List Vcall.Edit)
    (covers : ∀ e ∈ Vcall.edits, changed e ∈ selected.map changed) :
    2 ≤ selected.length := by
  have distinct : (basis.map changed).Nodup := by decide
  have subset : basis.map changed ⊆ selected.map changed := by
    intro k member
    obtain ⟨e, _, rfl⟩ := List.mem_map.mp member
    exact covers e (enumeration e)
  simpa [basis] using PackIndexing.required_length _ _ distinct subset

end UnanchoredCovariantResult


namespace UnnamedCovariantThunk

open Vcall (changed)

/-- Without a named thunk, the header establishes the virtual conversion
    obligation, while the retained return words cannot establish which one
    the affected call uses. -/
def recovered (named : Bool) (e : Vcall.Edit) : Option (Nat × Nat) :=
  LocalCovariantTableRtti.recovered named named true e

theorem unnamed_thunk_insufficient : ¬ Exact (recovered false) changed :=
  LocalCovariantTableRtti.unmatched_table_insufficient false false true rfl

theorem client_distinguishes : Exact UnanchoredCovariantResult.observes changed :=
  UnanchoredCovariantResult.client_distinguishes

theorem enumeration (e : Vcall.Edit) : e ∈ Vcall.edits := Vcall.enumeration e

theorem basis_covers (e : Vcall.Edit) :
    changed e ∈ UnanchoredCovariantResult.basis.map changed :=
  UnanchoredCovariantResult.basis_covers e

theorem minimum_comparisons (selected : List Vcall.Edit)
    (covers : ∀ e ∈ Vcall.edits, changed e ∈ selected.map changed) :
    2 ≤ selected.length :=
  UnanchoredCovariantResult.minimum_comparisons selected covers

end UnnamedCovariantThunk

end AbiLean.SysvCxxSecondaryDestructors
