import AbiLean.SysvCxxVttLifetime

namespace AbiLean.SysvCxxVttNested

open AbiLean.HiddenContracts
open AbiLean.SysvCxxVttLifetime (Profile Edit broken edits basis named)

/- The first bit retargets L's entry inside D's sub-VTT for M.
   The second bit retargets L's entry in the standalone VTT for M. -/
inductive Route
  | nested | standalone
  deriving DecidableEq

def phase (p : Profile) : Route → Nat
  | .nested => if p.1 then 10 else 20
  | .standalone => if p.2 then 10 else 20

def trace (p : Profile) : List Nat :=
  [phase p .standalone, 30, 30, phase p .nested, 30, 40]

def observe (qs : List Route) (e : Edit) :=
  qs.map fun q => (phase e.1 q, phase e.2 q)

def schedule : List Route := [.nested, .standalone]

theorem routes_sufficient : Exact (observe schedule) broken := by
  refine ⟨fun xs => xs.any fun (a, b) => a != b, ?_⟩
  rintro ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> rfl

private def only : Route → Profile
  | .nested => (true, false)
  | .standalone => (false, true)

theorem route_required (qs : List Route) (q : Route)
    (exactness : Exact (observe qs) broken) : q ∈ qs := by
  apply Classical.byContradiction
  intro missing
  have equal : observe qs ((false, false), (false, false)) =
      observe qs ((false, false), only q) := by
    apply List.map_congr_left
    intro r member
    have distinct : q ≠ r := fun eq => missing (eq ▸ member)
    cases q <;> cases r <;> simp_all [phase, only]
  have same := exactness.same_label _ _ equal
  cases q <;> cases same

theorem minimum_routes (qs : List Route) (exactness : Exact (observe qs) broken) :
    schedule.length ≤ qs.length := by
  have distinct : schedule.Nodup := by decide
  exact PackIndexing.required_length _ _ distinct fun q _ => route_required qs q exactness

/-- The second component denotes the construction routes a released client uses. -/
abbrev ClientCase := Edit × Profile

def localTargets (c : ClientCase) := named c.1

def clientBreak (c : ClientCase) : Bool :=
  (c.2.1 && c.1.1.1 != c.1.2.1) || (c.2.2 && c.1.1.2 != c.1.2.2)

theorem local_targets_insufficient : ¬ Exact localTargets clientBreak := by
  intro h
  let nestedOnly : Edit := ((false, false), (true, false))
  cases h.same_label (nestedOnly, (true, false)) (nestedOnly, (false, true)) rfl

/-- A client-visible difference always has a corresponding local target edit in this family. -/
theorem necessary_local_edit (c : ClientCase) (h : clientBreak c = true) :
    broken c.1 = true := by
  rcases c with ⟨⟨⟨a, b⟩, ⟨c, d⟩⟩, ⟨usesNested, usesStandalone⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> simp_all [clientBreak, broken]

theorem exported_targets_sufficient : Exact named broken :=
  AbiLean.SysvCxxVttLifetime.named_sufficient

/-- A verified symbol companion restores the named target projection.
    An absent or rejected companion supplies no local target observation. -/
def companionTargets (verified : Bool) (e : Edit) :=
  if verified then some (named e) else none

theorem verified_companion_exact : Exact (companionTargets true) broken := by
  obtain ⟨classify, agrees⟩ := exported_targets_sufficient
  exact ⟨fun seen => seen.elim false classify, agrees⟩

theorem unverified_companion_insufficient :
    ¬ Exact (companionTargets false) broken := by
  intro h
  cases h.same_label ((false, false), (false, false)) ((false, false), (true, false)) rfl

theorem verified_companion_client_insufficient :
    ¬ Exact (fun c : ClientCase => companionTargets true c.1) clientBreak := by
  intro h
  obtain ⟨classify, agrees⟩ := h
  exact local_targets_insufficient ⟨fun seen => classify (some seen), agrees⟩

/-- Without a debug link, an absent ID on either side cannot establish identity. -/
def buildIdTargets (image companion : Option Nat) :=
  companionTargets (image.isSome && image == companion)

theorem matching_build_id_exact (id : Nat) :
    Exact (buildIdTargets (some id) (some id)) broken := by
  simpa [buildIdTargets] using verified_companion_exact

theorem unverified_build_id_insufficient (image companion : Option Nat)
    (notMatched : (image.isSome && image == companion) = false) :
    ¬ Exact (buildIdTargets image companion) broken := by
  simpa [buildIdTargets, notMatched] using unverified_companion_insufficient

theorem enumeration (e : Edit) : e ∈ edits :=
  AbiLean.SysvCxxVttLifetime.enumeration e

theorem basis_covers (e : Edit) : named e ∈ basis.map named :=
  AbiLean.SysvCxxVttLifetime.basis_covers e

theorem minimum_comparisons (selected : List Edit)
    (covers : ∀ e ∈ edits, named e ∈ selected.map named) : 9 ≤ selected.length :=
  AbiLean.SysvCxxVttLifetime.minimum_comparisons selected covers

end AbiLean.SysvCxxVttNested
