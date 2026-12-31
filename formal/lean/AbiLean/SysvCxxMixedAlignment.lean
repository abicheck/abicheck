import AbiLean.SysvCxxNestedPadding
import AbiLean.UnnamedRecords

namespace AbiLean.SysvCxxMixedAlignment

open AbiLean.SysvCxxNestedPadding (Containment containments)
open AbiLean.Layout (alignUp)

/-- Power-of-two alignments from 1 through 64 bytes. -/
abbrev Alignment := Fin 7

def bytes (a : Alignment) : Nat := 2 ^ a.val

def larger (a b : Alignment) : Alignment := if a.val ≤ b.val then b else a

theorem bytes_positive (a : Alignment) : 0 < bytes a := Nat.pow_pos (by decide)

private theorem divides_larger (a b : Alignment) :
    bytes a ∣ bytes (larger a b) ∧ bytes b ∣ bytes (larger a b) := by
  unfold larger bytes
  split
  · rename_i h
    exact ⟨Nat.pow_dvd_pow 2 h, Nat.dvd_refl _⟩
  · rename_i h
    exact ⟨Nat.dvd_refl _, Nat.pow_dvd_pow 2 (by omega)⟩

private theorem divides64 (a : Alignment) : bytes a ∣ 64 :=
  Nat.pow_dvd_pow 2 (by have := a.isLt; omega : a.val ≤ 6)

structure Step where
  mode : Containment
  field : Alignment
  deriving DecidableEq

structure Placement where
  offset : Nat
  size : Nat
  alignment : Alignment
  deriving DecidableEq

def Placement.shift (p : Placement) (delta : Nat) : Placement :=
  { p with offset := delta + p.offset, size := delta + p.size }

/-- A nonvirtual subobject is followed by one byte whose field alignment
    can differ from the subobject's own alignment. The wrappers are nonempty
    and permit tail-padding reuse in base and overlapping-member mode. -/
def place (data : Nat) (inner : Alignment) (step : Step) : Placement :=
  let occupied := match step.mode with
    | .ordinary => alignUp data (bytes inner)
    | .base | .overlapping => data
  let offset := alignUp occupied (bytes step.field)
  let outer := larger inner step.field
  ⟨offset, alignUp (offset + 1) (bytes outer), outer⟩

theorem place_shift (data delta : Nat) (inner : Alignment) (step : Step)
    (multiple : bytes (larger inner step.field) ∣ delta) :
    place (delta + data) inner step = (place data inner step).shift delta := by
  obtain ⟨innerDvd, fieldDvd⟩ := divides_larger inner step.field
  have innerShift := UnnamedRecords.alignUp_shift (bytes_positive inner) (Nat.dvd_trans innerDvd multiple)
  have fieldShift := UnnamedRecords.alignUp_shift (bytes_positive step.field) (Nat.dvd_trans fieldDvd multiple)
  have outerShift := UnnamedRecords.alignUp_shift (bytes_positive (larger inner step.field)) multiple
  rcases step with ⟨mode, field⟩
  cases mode <;> simp [place, Placement.shift, innerShift, fieldShift, outerShift, Nat.add_assoc]

def chain (data : Nat) (inner : Alignment) : List Step → List Placement
  | [] => []
  | step :: rest =>
    let p := place data inner step
    p :: chain (p.offset + 1) p.alignment rest

/-- A common displacement is valid for every future alignment transition. -/
theorem chain_shift (data blocks : Nat) (inner : Alignment) (steps : List Step) :
    chain (64 * blocks + data) inner steps =
      (chain data inner steps).map (fun p => p.shift (64 * blocks)) := by
  induction steps generalizing data inner with
  | nil => rfl
  | cons step rest ih =>
    have dvd : bytes (larger inner step.field) ∣ 64 * blocks :=
      Nat.dvd_trans (divides64 _) (Nat.dvd_mul_right _ _)
    simp only [chain, place_shift data _ inner step dvd, Placement.shift,
      Nat.add_assoc, List.map_cons, ih]

def phase (data period : Nat) : Nat := (data - 1) % period + 1

theorem phase_split (data period : Nat) (positive : 0 < data) :
    period * ((data - 1) / period) + phase data period = data := by
  have eq := Nat.div_add_mod (data - 1) period
  unfold phase
  omega

theorem chain_by_phase (data : Nat) (inner : Alignment) (steps : List Step) (positive : 0 < data) :
    chain data inner steps = (chain (phase data 64) inner steps).map
      (fun p => p.shift (64 * ((data - 1) / 64))) := by
  simpa only [phase_split data 64 positive] using chain_shift (phase data 64) ((data - 1) / 64) inner steps

private def alignments : List Alignment := List.finRange 7

private theorem alignment_member (a : Alignment) : a ∈ alignments := by
  exact List.mem_iff_getElem.mpr ⟨a.val, by simp [alignments],
    by simp [alignments]⟩

def transitions : List (Alignment × Step × Nat) :=
  alignments.flatMap fun inner => alignments.flatMap fun field => containments.flatMap fun mode =>
    (List.range (bytes (larger inner field))).map fun i => (inner, ⟨mode, field⟩, i + 1)

private theorem flatMap_length {α β : Type} (xs : List α) (f : α → List β) :
    (xs.flatMap f).length = (xs.map fun x => (f x).length).sum := by
  induction xs with
  | nil => rfl
  | cons x xs ih => simp [List.flatMap_cons, ih]

theorem transition_count : transitions.length = 4233 := by
  simp only [transitions, flatMap_length, List.length_map, List.length_range]
  decide

theorem transition_complete (inner : Alignment) (step : Step) (n : Nat)
    (bounds : 1 ≤ n ∧ n ≤ bytes (larger inner step.field)) :
    (inner, step, n) ∈ transitions := by
  rcases step with ⟨mode, field⟩
  have modeMem : mode ∈ containments := by cases mode <;> decide
  exact List.mem_flatMap.mpr ⟨inner, alignment_member _, List.mem_flatMap.mpr
    ⟨field, alignment_member _, List.mem_flatMap.mpr ⟨mode, modeMem,
      List.mem_map.mpr ⟨n - 1, List.mem_range.mpr (by simp at bounds; omega), by simp; omega⟩⟩⟩⟩

def table : List ((Alignment × Step × Nat) × Placement) :=
  transitions.map fun (inner, step, n) => ((inner, step, n), place n inner step)

def tableStep (data : Nat) (inner : Alignment) (step : Step) : Option Placement :=
  let period := bytes (larger inner step.field)
  let row := (inner, step, phase data period)
  let delta := period * ((data - 1) / period)
  (table.find? fun entry => decide (entry.1 = row)).map fun entry => entry.2.shift delta

theorem tableStep_exact (data : Nat) (inner : Alignment) (step : Step) (positive : 0 < data) :
    tableStep data inner step = some (place data inner step) := by
  let period := bytes (larger inner step.field)
  let origin := phase data period
  let key := (inner, step, origin)
  have phaseBounds : 1 ≤ origin ∧ origin ≤ period := by
    have := Nat.mod_lt (data - 1) (bytes_positive (larger inner step.field))
    dsimp [origin, phase, period]
    omega
  have present := transition_complete inner step origin phaseBounds
  have found : transitions.find? (fun entry => decide (entry = key)) = some key := by
    cases eq : transitions.find? (fun entry => decide (entry = key)) with
    | none => exact False.elim (List.find?_eq_none.mp eq _ present (by simp [key]))
    | some entry => exact congrArg some (of_decide_eq_true
        (List.find?_some (p := fun entry => decide (entry = key)) eq))
  have shift := place_shift origin (period * ((data - 1) / period)) inner step (Nat.dvd_mul_right _ _)
  rw [phase_split data period positive] at shift
  unfold tableStep table
  simp only [List.find?_map, Function.comp_def, found, Option.map_some]
  exact congrArg some shift.symm

def tableChain (data : Nat) (inner : Alignment) : List Step → Option (List Placement)
  | [] => some []
  | step :: rest => do
    let row ← tableStep data inner step
    let tail ← tableChain (row.offset + 1) row.alignment rest
    return row :: tail

theorem tableChain_exact (data : Nat) (inner : Alignment) (steps : List Step) (positive : 0 < data) :
    tableChain data inner steps = some (chain data inner steps) := by
  induction steps generalizing data inner with
  | nil => rfl
  | cons step rest ih =>
    have next := ih ((place data inner step).offset + 1) (place data inner step).alignment
      (Nat.zero_lt_succ _)
    simp [tableChain, chain, tableStep_exact _ _ _ positive, next]

/-- The second component is the number of bytes after the first live byte.
    Field size affects the next extent, but never the current field offset. -/
abbrev SizedStep := Step × Nat

def placeSized (data : Nat) (inner : Alignment) (step : SizedStep) : Placement :=
  let p := place data inner step.1
  { p with size := alignUp (p.offset + (step.2 + 1)) (bytes p.alignment) }

def sizedChain (data : Nat) (inner : Alignment) : List SizedStep → List Placement
  | [] => []
  | step :: rest =>
    let p := placeSized data inner step
    p :: sizedChain (p.offset + (step.2 + 1)) p.alignment rest

def tableSizedChain (data : Nat) (inner : Alignment) : List SizedStep → Option (List Placement)
  | [] => some []
  | step :: rest => do
    let p ← tableStep data inner step.1
    let endOfField := p.offset + (step.2 + 1)
    let tail ← tableSizedChain endOfField p.alignment rest
    return { p with size := alignUp endOfField (bytes p.alignment) } :: tail

/-- Variable field sizes need no additional finite table rows. The live
    extent after each field is its observed offset plus its byte size. -/
theorem tableSizedChain_exact (data : Nat) (inner : Alignment) (steps : List SizedStep)
    (positive : 0 < data) : tableSizedChain data inner steps = some (sizedChain data inner steps) := by
  induction steps generalizing data inner with
  | nil => rfl
  | cons step rest ih =>
    let p := place data inner step.1
    have next := ih (p.offset + (step.2 + 1)) p.alignment (by omega)
    simp [tableSizedChain, sizedChain, placeSized, tableStep_exact _ _ _ positive, next, p]

theorem sizedChain_shift (data blocks : Nat) (inner : Alignment) (steps : List SizedStep) :
    sizedChain (64 * blocks + data) inner steps =
      (sizedChain data inner steps).map (fun p => p.shift (64 * blocks)) := by
  induction steps generalizing data inner with
  | nil => rfl
  | cons step rest ih =>
    let p := place data inner step.1
    have dvd : bytes (larger inner step.1.field) ∣ 64 * blocks :=
      Nat.dvd_trans (divides64 _) (Nat.dvd_mul_right _ _)
    have rounded : alignUp (64 * blocks + (p.offset + (step.2 + 1))) (bytes p.alignment) =
        64 * blocks + alignUp (p.offset + (step.2 + 1)) (bytes p.alignment) :=
      UnnamedRecords.alignUp_shift (bytes_positive _) dvd _
    simp [sizedChain, placeSized, place_shift data _ inner step.1 dvd, Placement.shift,
      Nat.add_assoc, ← show p = place data inner step.1 from rfl, rounded, ih]

theorem uniform_chain (data : Nat) (modes : List Containment) :
    (chain data 3 (modes.map fun mode => ⟨mode, 0⟩)).map
      (fun p => (p.offset, p.size)) = SysvCxxNestedPadding.chain data modes := by
  have unit (n : Nat) : alignUp n 1 = n := by simp [Layout.alignUp]
  have field : bytes (0 : Alignment) = 1 := rfl
  have inner : bytes (3 : Alignment) = 8 := rfl
  have outer : larger (3 : Alignment) 0 = 3 := by decide
  induction modes generalizing data with
  | nil => rfl
  | cons mode rest ih =>
    cases mode <;> simp [chain, place, SysvCxxNestedPadding.chain, SysvCxxNestedPadding.marker,
      SysvCxxNestedPadding.complete8, field, inner, outer, unit, ih]

private theorem ordinary_hits_boundary (n : Nat) (inner field : Alignment)
    (bounds : 1 ≤ n ∧ n ≤ bytes (larger inner field)) :
    (place n inner ⟨.ordinary, field⟩).offset = bytes (larger inner field) := by
  unfold place
  dsimp only
  unfold larger at bounds ⊢
  by_cases le : inner.val ≤ field.val
  · simp only [if_pos le] at bounds ⊢
    have dvd : bytes inner ∣ bytes field := Nat.pow_dvd_pow 2 le
    have rounded : alignUp (bytes field) (bytes inner) = bytes field :=
      (ReservedSpace.alignUp_eq_iff (bytes_positive inner) dvd).mpr ⟨Nat.le_refl _, by
        have := bytes_positive inner; omega⟩
    have high := Layout.alignUp_mono (bytes inner) bounds.2
    rw [rounded] at high
    have low := Layout.le_alignUp n (bytes inner) (bytes_positive inner)
    exact (ReservedSpace.alignUp_eq_iff (bytes_positive field) (Nat.dvd_refl _)).mpr
      ⟨high, by omega⟩
  · simp only [if_neg le] at bounds ⊢
    have innerEq : alignUp n (bytes inner) = bytes inner :=
      (ReservedSpace.alignUp_eq_iff (bytes_positive inner) (Nat.dvd_refl _)).mpr
        ⟨bounds.2, by omega⟩
    rw [innerEq]
    have dvd : bytes field ∣ bytes inner := Nat.pow_dvd_pow 2 (by omega)
    exact (ReservedSpace.alignUp_eq_iff (bytes_positive field) dvd).mpr ⟨Nat.le_refl _, by
      have := bytes_positive field; omega⟩

/-- Even for a single pair of alignments the local period cannot be shrunk:
    an ordinary member distinguishes every phase by its relative offset. -/
theorem local_phases_distinct (inner field : Alignment) (a b : Nat)
    (ha : 1 ≤ a ∧ a ≤ bytes (larger inner field))
    (hb : 1 ≤ b ∧ b ≤ bytes (larger inner field))
    (same : (place a inner ⟨.ordinary, field⟩).offset - a =
      (place b inner ⟨.ordinary, field⟩).offset - b) : a = b := by
  rw [ordinary_hits_boundary a inner field ha, ordinary_hits_boundary b inner field hb] at same
  omega

def paddingProbe (n : Nat) : Nat :=
  (place n 6 ⟨.ordinary, 0⟩).offset - n

theorem phases_distinct (a b : Nat) (ha : 1 ≤ a ∧ a ≤ 64) (hb : 1 ≤ b ∧ b ≤ 64)
    (same : paddingProbe a = paddingProbe b) : a = b := by
  exact local_phases_distinct 6 0 a b ha hb same

theorem phase_basis_minimum (selected : List Nat)
    (covers : ∀ n, 1 ≤ n ∧ n ≤ 64 → paddingProbe n ∈ selected.map paddingProbe) :
    64 ≤ selected.length := by
  let phases := (List.range 64).map (· + 1)
  have distinct : (phases.map paddingProbe).Nodup := by decide
  have subset : phases.map paddingProbe ⊆ selected.map paddingProbe := by
    intro key member
    obtain ⟨n, hn, rfl⟩ := List.mem_map.mp member
    obtain ⟨i, hi, rfl⟩ := List.mem_map.mp hn
    exact covers _ ⟨by omega, by have := List.mem_range.mp hi; omega⟩
  simpa [phases] using PackIndexing.required_length _ _ distinct subset

def longChains : List (Nat × Alignment × List Step) :=
  let fieldAlignments : List Alignment := [3, 2, 1, 2, 4, 0, 1, 0, 2, 1, 3, 0, 1, 0, 2, 3, 0]
  let old := fieldAlignments.map fun a => Step.mk .overlapping a
  let replacement := (fieldAlignments.zip (List.range fieldAlignments.length)).map fun (a, i) =>
    Step.mk (if i = 10 then .ordinary else .overlapping) a
  [ (65, 0, alignments.map (fun field => ⟨.base, field⟩))
  , (63, 1, (alignments.reverse ++ alignments).map (fun field => ⟨.overlapping, field⟩))
  , (9, 3, (List.replicate 5 [⟨.base, 4⟩, ⟨.ordinary, 2⟩, ⟨.overlapping, 6⟩]).flatten)
  , (1, 0, old)
  , (1, 0, replacement) ]

def sizedFixtures : List (Nat × Alignment × List SizedStep) :=
  [ (513, 1, (List.replicate 4 [(⟨.base, 4⟩, 64), (⟨.ordinary, 0⟩, 32), (⟨.overlapping, 6⟩, 127)]).flatten)
  , (95, 5, (alignments.reverse.zip (List.range 7)).map fun (a, n) => (⟨.overlapping, a⟩, n * n)) ]

end AbiLean.SysvCxxMixedAlignment
