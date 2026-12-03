import AbiLean.CallableDeducedTypes

namespace AbiLean.CallableIndirectionTransforms

open CallableDeducedTypes

-- The tags distinguish the six operand profiles, result versus parameter,
-- and member versus free pointer. The outer-extent and collapsing-reference
-- profiles have equal operand results by the independent compiler replay.
abbrev Profile := Fin 6 × Bool × Bool
abbrev Row := Profile × DeducedRow
abbrev Observation := Profile × (Bool × Bool) × Option (Bool × Bool)

def profiles : List Profile :=
  ([0, 1, 2, 3, 4, 5] : List (Fin 6)).flatMap fun kind =>
    ThreeCallableLevels.bits.flatMap fun result =>
      ThreeCallableLevels.bits.map (kind, result, ·)

def stable (profile : Profile) : Bool := profile.1 == 2 || profile.1 == 5

def variants (profile : Profile) : List DeducedRow :=
  if stable profile then stableIntrinsicCanonical else intrinsicCanonical

def project (stableResult : Bool) (row : DeducedRow) : (Bool × Bool) × Option (Bool × Bool) :=
  (observeStableResult row, if stableResult then none else some (row.1.1, row.2.1))

def observe (row : Row) : Observation := (row.1, project (stable row.1) row.2)

def reference : List Row := profiles.flatMap fun profile =>
  CallableDeducedTypes.reference.map (profile, ·)

def canonical : List Row := profiles.flatMap fun profile =>
  (variants profile).map (profile, ·)

theorem reference_size : reference.length = 3456 := by
  simp [reference, List.flatMap, profiles, ThreeCallableLevels.bits,
        CallableDeducedTypes.reference_size]

set_option maxRecDepth 4096 in
theorem canonical_size : canonical.length = 288 := by decide

theorem profile_covered (profile : Profile) : profile ∈ profiles := by
  rcases profile with ⟨kind, result, member⟩
  have casesKind : kind = 0 ∨ kind = 1 ∨ kind = 2 ∨ kind = 3 ∨ kind = 4 ∨ kind = 5 := by omega
  rcases casesKind with h | h | h | h | h | h <;> subst kind <;>
    cases result <;> cases member <;> decide

theorem variant_covered (profile : Profile) (row : DeducedRow) :
    project (stable profile) row ∈ (variants profile).map (project (stable profile)) := by
  rcases row with ⟨⟨oldOperand, oldCallback, oldSpelling⟩, ⟨newOperand, newCallback, newSpelling⟩⟩
  cases stableProfile : stable profile <;>
    cases oldOperand <;> cases oldCallback <;> cases newOperand <;> cases newCallback <;>
    simp only [variants, project, stableProfile, observeStableResult, Bool.false_eq_true,
               if_false, if_true] <;> decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨sample, member, equal⟩ := List.mem_map.mp (variant_covered row.1 row.2)
  refine List.mem_map.mpr ⟨(row.1, sample), ?_, congrArg (row.1, ·) equal⟩
  exact List.mem_flatMap.mpr ⟨row.1, profile_covered row.1, List.mem_map.mpr ⟨sample, member, rfl⟩⟩

private theorem projected_variants_nodup (profile : Profile) :
    ((variants profile).map (project (stable profile))).Nodup := by
  cases stableProfile : stable profile <;>
    simp only [variants, stableProfile, Bool.false_eq_true, if_false, if_true] <;> decide

private theorem observed_canonical_nodup : (canonical.map observe).Nodup := by
  rw [canonical, List.map_flatMap]
  apply List.pairwise_flatMap.mpr
  constructor
  · intro profile _
    have distinct := List.pairwise_map.mp (projected_variants_nodup profile)
    apply List.pairwise_map.mpr
    apply List.pairwise_map.mpr
    exact distinct.imp fun different equal => different (congrArg Prod.snd equal)
  · have distinct : profiles.Nodup := by decide
    apply distinct.imp
    intro first second different left leftMember right rightMember equal
    obtain ⟨_, leftRowMember, leftObserved⟩ := List.mem_map.mp leftMember
    obtain ⟨_, rightRowMember, rightObserved⟩ := List.mem_map.mp rightMember
    obtain ⟨_, _, leftTag⟩ := List.mem_map.mp leftRowMember
    obtain ⟨_, _, rightTag⟩ := List.mem_map.mp rightRowMember
    rw [← leftTag] at leftObserved
    rw [← rightTag] at rightObserved
    exact different (congrArg Prod.fst (leftObserved.trans (equal.trans rightObserved.symm)))

theorem minimum_tagged_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 288 ≤ schedule.length := by
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length _ _ observed_canonical_nodup subset

end AbiLean.CallableIndirectionTransforms
