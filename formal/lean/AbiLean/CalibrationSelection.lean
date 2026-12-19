import AbiLean.PackIndexing

/- One row costs one directed release comparison at fixed evidence and
   frontend. A mixed case must exercise a real break and a protected entity
   together. The independent replay checks these labels and the hit sets. -/
namespace AbiLean.CalibrationSelection

inductive Polarity where
  | positive | control | mixed
  deriving DecidableEq

structure Row (Fault : Type) where
  name : String
  polarity : Polarity
  hits : List Fault

variable {F K : Type}

/-- Retain all keys and every fault observed anywhere in the full schedule.
    Faults may have different witnesses from the keys. -/
def Preserves (key : Row F → K) (full selected : List (Row F)) : Prop :=
  selected ⊆ full ∧ full.map key ⊆ selected.map key ∧
  (∀ f, (∃ r ∈ full, f ∈ r.hits) ↔ (∃ r ∈ selected, f ∈ r.hits))

/-- A stronger, per-key certificate suffices even for a partial fault
    inventory. The key can include the family alongside the polarity. -/
theorem preserves_by_key (key : Row F → K) (full selected : List (Row F))
    (subset : selected ⊆ full)
    (cover : ∀ r ∈ full, ∃ s ∈ selected, key s = key r ∧ r.hits ⊆ s.hits) :
    Preserves key full selected := by
  refine ⟨subset, ?_, ?_⟩
  · intro k hk
    obtain ⟨r, hr, rfl⟩ := List.mem_map.mp hk
    obtain ⟨s, hs, same, _⟩ := cover r hr
    exact List.mem_map.mpr ⟨s, hs, same⟩
  · intro f
    constructor
    · rintro ⟨r, hr, hit⟩
      obtain ⟨s, hs, _, kept⟩ := cover r hr
      exact ⟨s, hs, kept hit⟩
    · rintro ⟨s, hs, hit⟩
      exact ⟨s, subset hs, hit⟩

/-- Each comparison has only one key. A distinct family/polarity key
    for every case therefore rules out any size reduction. -/
theorem minimum_for_keys [DecidableEq K] [BEq K] [LawfulBEq K]
    {key : Row F → K} {full selected : List (Row F)}
    (kept : Preserves key full selected) (required : List K)
    (unique : required.Nodup) (present : required ⊆ full.map key) :
    required.length ≤ selected.length := by
  simpa using PackIndexing.required_length required (selected.map key) unique
    (fun _ hk => kept.2.1 (present hk))

theorem minimum_polarities {full selected : List (Row F)}
    (kept : Preserves Row.polarity full selected)
    (all : ∀ p, p ∈ full.map Row.polarity) :
    3 ≤ selected.length :=
  minimum_for_keys kept [.positive, .control, .mixed] (by decide) (fun _ _ => all _)

/- The six synthetic faults applicable to symmetric stripped L2. Missing
   headers have separate evidence obligations outside this profile. -/
inductive Fault where
  | always_breaking | always_compatible | always_unknown
  | all_records_public | ignore_pointer_records | wrong_entity
  deriving DecidableEq

def witnesses : List (Row Fault) :=
  [⟨"record/break", .positive,
    [.always_compatible, .always_unknown, .ignore_pointer_records, .wrong_entity]⟩,
   ⟨"record/control", .control,
    [.always_breaking, .always_unknown, .all_records_public]⟩,
   ⟨"mixed", .mixed,
    [.always_compatible, .always_unknown, .all_records_public, .wrong_entity]⟩]

theorem all_polarities (p : Polarity) : p ∈ witnesses.map Row.polarity := by
  cases p <;> decide

theorem all_faults (f : Fault) : ∃ r ∈ witnesses, f ∈ r.hits := by
  cases f <;> simp [witnesses]

/-- Any replay containing the exported rows has this minimum for the
    polarity and global fault projection. This does not certify coverage
    of additional language features or per-family fault detection. -/
theorem minimum_l2 (full : List (Row Fault)) (contains : witnesses ⊆ full) :
    Preserves Row.polarity full witnesses ∧ witnesses.length = 3 ∧
    ∀ selected, Preserves Row.polarity full selected → witnesses.length ≤ selected.length := by
  refine ⟨⟨contains, fun _ _ => all_polarities _, ?_⟩, rfl, ?_⟩
  · intro f
    constructor
    · exact fun _ => all_faults f
    · rintro ⟨r, hr, hit⟩
      exact ⟨r, contains hr, hit⟩
  · intro selected kept
    apply minimum_polarities kept
    intro p
    obtain ⟨r, hr, same⟩ := List.mem_map.mp (all_polarities p)
    exact List.mem_map.mpr ⟨r, contains hr, same⟩

end AbiLean.CalibrationSelection
