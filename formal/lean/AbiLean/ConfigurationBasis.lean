import AbiLean.PackIndexing

/- Six independent binary choices from the single-factors fixture.
   A proof about keys. The GCC replay separately checks their interpretation. -/
namespace AbiLean.ConfigurationBasis

structure Cell where
  dialect : Bool
  opt : Bool
  shortEnum : Bool
  pack : Bool
  noRtti : Bool
  unsignedChar : Bool
  deriving DecidableEq

def layout (x : Cell) := (x.shortEnum, x.pack, x.unsignedChar)
def jointKey (x : Cell) := (layout x, x.dialect, x.opt && x.noRtti)

private def bits := [false, true]

def separate : List Cell :=
  bits.flatMap fun e => bits.flatMap fun p => bits.map fun c => ⟨c, e, e, p, p, c⟩

def joint : List Cell :=
  bits.flatMap fun d => bits.flatMap fun j =>
    bits.flatMap fun e => bits.flatMap fun p => bits.map fun c => ⟨d, j, e, p, j, c⟩

/-- Each projection may use a different witness. -/
def CoversSeparate (s : List Cell) : Prop :=
  ∀ x : Cell, layout x ∈ s.map layout ∧ x.dialect ∈ s.map Cell.dialect ∧
    (x.opt, x.noRtti) ∈ s.map (fun y => (y.opt, y.noRtti))

theorem separate_covers : CoversSeparate separate := by
  intro x
  have member (e p c : Bool) : Cell.mk c e e p p c ∈ separate := by
    cases e <;> cases p <;> cases c <;> decide
  exact ⟨List.mem_map.mpr ⟨_, member x.shortEnum x.pack x.unsignedChar, rfl⟩,
         List.mem_map.mpr ⟨_, member false false x.dialect, rfl⟩,
         List.mem_map.mpr ⟨_, member x.opt x.noRtti false, rfl⟩⟩

theorem joint_covers (x : Cell) : jointKey x ∈ joint.map jointKey := by
  have mem (v : Bool) : v ∈ bits := by cases v <;> decide
  let j := x.opt && x.noRtti
  apply List.mem_map.mpr
  refine ⟨⟨x.dialect, j, x.shortEnum, x.pack, j, x.unsignedChar⟩, ?_, ?_⟩
  · exact List.mem_flatMap.mpr ⟨_, mem x.dialect, List.mem_flatMap.mpr ⟨_, mem j,
      List.mem_flatMap.mpr ⟨_, mem x.shortEnum, List.mem_flatMap.mpr ⟨_, mem x.pack,
        List.mem_map.mpr ⟨_, mem x.unsignedChar, rfl⟩⟩⟩⟩⟩
  · simp [jointKey, layout, j]

theorem sizes : separate.length = 8 ∧ joint.length = 32 := by decide

private theorem bound {K : Type} [DecidableEq K] [BEq K] [LawfulBEq K]
    (key : Cell → K) (s candidates : List Cell)
    (unique : (s.map key).Nodup)
    (covered : ∀ x, key x ∈ candidates.map key) : s.length ≤ candidates.length := by
  have subset : s.map key ⊆ candidates.map key := by
    intro k hk
    obtain ⟨x, _, rfl⟩ := List.mem_map.mp hk
    exact covered x
  simpa using PackIndexing.required_length _ _ unique subset

theorem separate_minimum (s : List Cell) (h : CoversSeparate s) : 8 ≤ s.length := by
  rw [← sizes.1]
  exact bound layout separate s (by decide) (fun x => (h x).1)

set_option maxHeartbeats 2000000 in
theorem joint_minimum (s : List Cell)
    (h : ∀ x, jointKey x ∈ s.map jointKey) : 32 ≤ s.length := by
  rw [← sizes.2]
  exact bound jointKey joint s (by decide +kernel) h

end AbiLean.ConfigurationBasis
