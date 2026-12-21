import AbiLean.PackIndexing

/- Linux x86-64 SysV, one fixed default provider replaced by Packet
   { byte lead, Mode mode, wchar_t code, byte tail[12] }. The modeled enum
   has values 0 and 42. An omitted packing cap means natural alignment.
   This profile is per compiler, with one frozen consumer and one scanner
   evidence mode. It never equates compile command text or code bytes. -/
namespace AbiLean.UpgradeFlags

structure Profile where
  optimized : Bool
  cap : Nat
  shortEnum : Bool
  shortWide : Bool
  deriving DecidableEq

structure Layout where
  size : Nat
  alignment : Nat
  modeWidth : Nat
  wideWidth : Nat
  modeOffset : Nat
  codeOffset : Nat
  tailOffset : Nat
  deriving DecidableEq

def boundary (p : Profile) (width : Nat) : Nat :=
  if p.cap = 0 then width else min width p.cap

def roundUp (n align : Nat) := (n + align - 1) / align * align

def layout (p : Profile) : Layout :=
  let m := if p.shortEnum then 1 else 4
  let w := if p.shortWide then 2 else 4
  let a := boundary p m
  let b := boundary p w
  let code := roundUp (a + m) b
  let tail := code + w
  ⟨roundUp (tail + 12) (max a b), max a b, m, w, a, code, tail⟩

def full : List Profile :=
  [true, false].flatMap fun opt =>
    [0, 1, 2, 4].flatMap fun cap =>
      [false, true].flatMap fun e =>
        [false, true].map fun w => ⟨opt, cap, e, w⟩

/-- Pack 4 never constrains this fixture. Pack 2 becomes redundant when
    both switches are active and neither field needs four-byte alignment. -/
def representative (p : Profile) : Profile :=
  let redundant := p.cap = 4 ∨ (p.cap = 2 ∧ p.shortEnum ∧ p.shortWide)
  {p with optimized := true, cap := if redundant then 0 else p.cap}

def selected := full.filter fun p => decide (representative p = p)

theorem sizes : full.length = 32 ∧ full.Nodup ∧ selected.length = 11 := by
  decide +kernel

theorem domain (p : Profile) : p ∈ full ↔ p.cap ∈ [0,1,2,4] := by
  obtain ⟨o,c,e,w⟩ := p
  simp only [full, List.mem_flatMap, List.mem_map, Profile.mk.injEq]
  constructor
  · rintro ⟨_, _, _, hc, _, _, _, _, rfl, rfl, rfl, rfl⟩
    exact hc
  · intro hc
    exact ⟨o, by cases o <;> decide, c, hc, e, by cases e <;> decide,
           w, by cases w <;> decide, rfl, rfl, rfl, rfl⟩

theorem selected_in_full : selected ⊆ full := by
  intro p hp
  exact (List.mem_filter.mp hp).1

theorem canonical (p : Profile) (hp : p ∈ full) :
    representative p ∈ selected ∧ layout (representative p) = layout p := by
  have all : full.all (fun q => decide
      (representative q ∈ selected ∧ layout (representative q) = layout q)) = true := by
    decide +kernel
  exact of_decide_eq_true (List.all_eq_true.mp all p hp)

theorem covers (p : Profile) (hp : p ∈ full) : layout p ∈ selected.map layout :=
  List.mem_map.mpr ⟨_, canonical p hp⟩

/-- Model the initial bytes read by the frozen client on little-endian
    x86-64. Padding and out-of-bounds reads have no modeled value. -/
def sample (k : Layout) (offset : Nat) : Option Nat :=
  if offset ≥ k.size then none
  else if offset = 0 then some 7
  else if offset = k.modeOffset then some 42
  else if offset = k.codeOffset then some 85
  else if offset = k.tailOffset then some 119
  else if (k.modeOffset < offset ∧ offset < k.modeOffset + k.modeWidth) ∨
          (k.codeOffset < offset ∧ offset < k.codeOffset + k.wideWidth) ∨
          (k.tailOffset < offset ∧ offset < k.tailOffset + 12) then some 0
  else none

def baseline := layout ⟨true, 0, false, false⟩

def client (k : Layout) :=
  (sample k baseline.modeOffset, sample k baseline.codeOffset, sample k baseline.tailOffset)

/-- For this initializer the three samples discriminate every changed
    layout from the original. Changed layouts can still alias each other. -/
theorem client_witness (p : Profile) (hp : p ∈ full) :
    let s := client (layout p)
    s.1 ≠ none ∧ s.2.1 ≠ none ∧ s.2.2 ≠ none ∧
    (s = (some 42, some 85, some 119) ↔ layout p = baseline) := by
  have all : full.all (fun q => decide (
      let s := client (layout q)
      s.1 ≠ none ∧ s.2.1 ≠ none ∧ s.2.2 ≠ none ∧
      (s = (some 42, some 85, some 119) ↔ layout q = baseline))) = true := by
    decide +kernel
  exact of_decide_eq_true (List.all_eq_true.mp all p hp)

/-- Every list covering the precise layouts needs at least eleven builds
    even if it may choose arbitrary representatives and repeat them. -/
theorem minimum (schedule : List Profile)
    (all : ∀ p ∈ full, layout p ∈ schedule.map layout) :
    11 ≤ schedule.length := by
  have distinct : (selected.map layout).Nodup := by decide +kernel
  have included : selected.map layout ⊆ schedule.map layout := by
    intro l h
    obtain ⟨p, hp, rfl⟩ := List.mem_map.mp h
    exact all p (selected_in_full hp)
  simpa [sizes.2.2] using PackIndexing.required_length _ _ distinct included

/-- Checked per evidence mode on a full observation table. The signature
    can include frozen client bytes, verdicts and typed findings. -/
def Stable {α : Type} (observe : Profile → α) : Prop :=
  ∀ p ∈ full, observe (representative p) = observe p

theorem replay_iff {α : Type} (obs : Profile → α) :
    (∀ k answer,
    (∃ p ∈ full, layout p = k ∧ obs p = answer) ↔
    (∃ p ∈ selected, layout p = k ∧ obs p = answer)) ↔ Stable obs := by
  constructor
  · intro kept p hp
    obtain ⟨q, hq, eq, ans⟩ := (kept (layout p) (obs p)).mp ⟨p, hp, rfl, rfl⟩
    have unique : selected.all (fun a => selected.all (fun b =>
        decide (layout a = layout b → a = b))) = true := by decide +kernel
    have same := of_decide_eq_true (List.all_eq_true.mp
      (List.all_eq_true.mp unique _ (canonical p hp).1) _ hq)
    rw [same ((canonical p hp).2.trans eq.symm), ans]
  · intro h k answer
    constructor
    · rintro ⟨p, hp, rfl, rfl⟩
      exact ⟨_, (canonical p hp).1, (canonical p hp).2, h p hp⟩
    · rintro ⟨p, hp, hk, ha⟩
      exact ⟨p, selected_in_full hp, hk, ha⟩

def detects {α : Type} (base mutant : Profile → α) (schedule : List Profile) : Prop :=
  ∃ p ∈ schedule, base p ≠ mutant p

theorem retains_fault {α : Type} (base mutant : Profile → α)
    (hb : Stable base) (hm : Stable mutant) :
    detects base mutant full ↔ detects base mutant selected := by
  constructor
  · rintro ⟨p, hp, ne⟩
    exact ⟨_, (canonical p hp).1, by rw [hb p hp, hm p hp]; exact ne⟩
  · rintro ⟨p, hp, ne⟩
    exact ⟨p, selected_in_full hp, ne⟩

/-- A fault confined to any one layout is stable. Keeping all such faults
    detectable forces the same lower bound as precise layout coverage. -/
theorem stable_fault_minimum (schedule : List Profile)
    (keeps : ∀ f : Profile → Bool, Stable f →
      detects (fun _ => false) f full → detects (fun _ => false) f schedule) :
    11 ≤ schedule.length := by
  apply minimum schedule
  intro p hp
  let f := fun q => decide (layout q = layout p)
  have stable : Stable f := by
    intro q hq
    dsimp [f]
    rw [(canonical q hq).2]
  have kill : detects (fun _ => false) f full := ⟨p, hp, by simp [f]⟩
  obtain ⟨q, hq, h⟩ := keeps f stable kill
  exact List.mem_map.mpr ⟨q, hq, by simpa [f] using h⟩

/-- Even a constant baseline cannot certify a checker mutant that only
    changes the result for a provider compiled at -O0. -/
theorem optimizer_sensitive :
    detects (fun _ => true) Profile.optimized full ∧
    ¬ detects (fun _ => true) Profile.optimized selected := by
  constructor
  · exact ⟨⟨false, 0, false, false⟩, by decide +kernel, by decide⟩
  · rintro ⟨p, hp, hne⟩
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp hp).2
    exact hne (congrArg Profile.optimized fixed)

end AbiLean.UpgradeFlags
