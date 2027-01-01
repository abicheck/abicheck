/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageContract

/-!
# Exact observations over all post-binding page policies

Each of the two pages has three choices. A failed pointer read prevents
the data read, making the second choice irrelevant. A fixed installation
therefore has one, three, or five distinct observations, including full
fault coordinates and both returned words.
-/
namespace AbiLean.PageModes
open DataFiles (Host Base Primary Data)
open PageFiles (Supplied)
open PageModel (Mode modes normal policy Domain Event Seen inspect evaluate)
open PageRead (Denial Allowed First)
open DataAgreement (Bound Right)
open PageContract (Keeps)
open RelayFiles (File)

def choices : List Mode :=
  modes ++ [⟨some .protectedPage,some .protectedPage⟩,⟨some .protectedPage,some .unmapped⟩,
    ⟨some .unmapped,some .protectedPage⟩,⟨some .unmapped,some .unmapped⟩]

theorem exhaustive : choices.length = 9 ∧ choices.Nodup ∧ ∀ m, m ∈ choices := by
  refine ⟨by decide,by decide,?_⟩
  rintro ⟨s,d⟩
  cases s <;> cases d <;> repeat' first | cases ‹Denial› | decide

def normalize (m : Mode) : Mode :=
  match m.slot with
  | none => m
  | some why => ⟨some why,none⟩

theorem member (m : Mode) : normalize m ∈ modes := by
  obtain ⟨s,d⟩ := m
  cases s with
  | some r => cases r <;> simp [modes,normalize]
  | none =>
    cases d with
    | none => decide
    | some r => cases r <;> decide

theorem representatives :
    modes.length = 5 ∧ modes.Nodup ∧ ∀ m ∈ modes, normalize m = m := by decide

private theorem evaluate_normalize (u : Base) (d : Data) (m : Mode) :
    evaluate u d (normalize m) = evaluate u d m := by
  cases slot : m.slot <;> simp [normalize,evaluate,slot]

theorem inspect_normalize (h : Host) (c : Option File) (m : Mode) :
    inspect h c (normalize m) = inspect h c m := by
  simp only [inspect,evaluate_normalize]

variable {h : Host} {c : Option File} {m : Mode} {e : Event}
  {u : Base} {f : File} {d : Data} {x y : Nat}

theorem seen_iff : Seen h c (normalize m) e ↔ Seen h c m e := by
  rw [← PageModel.inspect_iff,← PageModel.inspect_iff,inspect_normalize]

theorem seen_modes : (∃ m, Seen h c m e) ↔ ∃ m ∈ modes, Seen h c m e :=
  ⟨fun ⟨m,obs⟩ => ⟨normalize m,member m,seen_iff.mpr obs⟩,
    fun ⟨m,_,obs⟩ => ⟨m,obs⟩⟩

def Exact (h : Host) (c : Option File) (es : List Event) : Prop :=
  es.Nodup ∧ ∀ e, e ∈ es ↔ ∃ m, Seen h c m e

def Rejected (e : Event) : Prop := e = .dependency ∨ e = .version ∨ e = .symbol

theorem failed (obs : Seen h c m e) (bad : Rejected e) : Exact h c [e] := by
  have stable (t : Mode) : Seen h c t e := by
    cases obs with
    | dependency base eq err => exact .dependency base eq err
    | version base eq file err => exact .version base eq file err
    | symbol base eq file err => exact .symbol base eq file err
    | ran => simp [Rejected] at bad
  refine ⟨by simp,fun q => ?_⟩
  rw [List.mem_singleton]
  exact ⟨fun eq => ⟨m,eq.symm ▸ obs⟩,fun ⟨t,seen⟩ => seen.unique (stable t)⟩

def success (x y : Nat) : Event :=
  .ran (.returned x y (NeededMachine.result x y % 256))

def slot (d : Data) (r : Denial) : Event := .ran (.fault 7 d.slot.value 0 r)

/-- Saturated subtraction gives offset zero for a read starting on page four. -/
def operand (d : Data) (r : Denial) : Event :=
  let k := 12288 - d.info.addend
  .ran (.fault 10 (d.info.addend+k) k r)

def outcomes (d : Data) (x y : Nat) : List Event :=
  if d.info.addend+4 ≤ 12288 then
    [success x y,slot d .protectedPage,slot d .unmapped]
  else
    [success x y,operand d .protectedPage,operand d .unmapped,slot d .protectedPage,slot d .unmapped]

theorem outcomes_length (d : Data) (x y : Nat) :
    (outcomes d x y).length = if d.info.addend+4 ≤ 12288 then 3 else 5 := by
  unfold outcomes
  split <;> rfl

theorem distinct (d : Data) (x y : Nat) : (outcomes d x y).Nodup := by
  unfold outcomes
  split <;> simp [success,slot,operand]

def observation (d : Data) (x y : Nat) (m : Mode) : Event :=
  match m.slot,m.data with
  | some r,_ => slot d r
  | none,none => success x y
  | none,some r => if d.info.addend+4 ≤ 12288 then success x y else operand d r

theorem first (file : Supplied u f d) (opened : m.slot = none) {r : Denial}
    (denied : m.data = some r) (touch : ¬ d.info.addend+4 ≤ 12288) :
    First (policy m 0) d.info.addend 4 (12288-d.info.addend) r := by
  obtain ⟨lo,hi⟩ := file.addend
  refine ⟨by omega,?_,?_⟩
  · intro j lt
    rw [policy,if_pos (by omega),opened]
  · rw [policy,if_neg (by omega),if_pos (by omega),denied]

theorem observed (base : Primary h u) (present : c = some f) (file : Supplied u f d)
    (ready : Bound u d) (left : DataMemory.load (PageImage.byte d.img) d.info.addend 4 = some x)
    (right : Right u y) (m : Mode) : Seen h c m (observation d x y m) := by
  unfold observation
  cases opened : m.slot with
  | some r => exact .ran base present file ready (.slot opened)
  | none =>
    cases mode : m.data with
    | none =>
      exact .ran base present file ready
        (.returned opened (by intro j _; simp [policy,mode,opened]) left right)
    | some r =>
      simp only
      split
      · rename_i endPos
        refine .ran base present file ready (.returned opened ?_ left right)
        obtain ⟨lo,_⟩ := file.addend
        intro j lt
        rw [policy,if_pos (by omega),opened]
      · rename_i endPos
        exact .ran base present file ready (.operand opened (first file opened mode endPos))

theorem linked (base : Primary h u) (present : c = some f) (file : Supplied u f d)
    (ready : Bound u d) :
    ∃ x y, Keeps h c normal x y ∧ Exact h c (outcomes d x y) := by
  obtain ⟨x,left⟩ := PageRead.load_exists file.total
  obtain ⟨y,right⟩ := base.operand
  have seen := observed base present file ready left right
  refine ⟨x,y,seen normal,distinct d x y,?_⟩
  intro e
  have eq (m : Mode) : Seen h c m e ↔ e = observation d x y m :=
    ⟨fun obs => obs.unique (seen m),fun same => same.symm ▸ seen m⟩
  rw [seen_modes]
  by_cases hi : d.info.addend+4 ≤ 12288 <;> simp [modes,eq,observation,normal,outcomes,hi]

theorem classify (dom : Domain h c) :
    (∃ e, Rejected e ∧ Exact h c [e]) ∨
    ∃ u f d x y, Primary h u ∧ c = some f ∧ Supplied u f d ∧ Bound u d ∧
      Keeps h c normal x y ∧ Exact h c (outcomes d x y) := by
  obtain ⟨e,seen⟩ := dom.total normal
  by_cases bad : Rejected e
  · exact .inl ⟨e,bad,failed seen bad⟩
  cases seen with
  | ran base present file ready _ =>
    obtain ⟨x,y,ok,exactSet⟩ := linked base present file ready
    exact .inr ⟨_,_,_,x,y,base,present,file,ready,ok,exactSet⟩
  | _ => simp [Rejected] at bad

/-- Every list of modes that realizes all possible events has at least
one entry per distinct event, including both reasons at each live site. -/
theorem minimum {es : List Event} (all : Exact h c es) {ms : List Mode}
    (full : ∀ e, (∃ m, Seen h c m e) → ∃ m ∈ ms, Seen h c m e) :
    es.length ≤ ms.length := by
  have fit : es.length ≤ (ms.filterMap (inspect h c)).length := by
    apply FiniteViews.cardinality all.1
    intro e mem
    obtain ⟨m,hit,obs⟩ := full e ((all.2 e).mp mem)
    exact List.mem_filterMap.mpr ⟨m,hit,obs.checked⟩
  exact Nat.le_trans fit (List.length_filterMap_le _ _)

theorem five_needed (base : Primary h u) (present : c = some f) (file : Supplied u f d)
    (ready : Bound u d) (touch : 12288 < d.info.addend+4) {ms : List Mode}
    (full : ∀ e, (∃ m, Seen h c m e) → ∃ m ∈ ms, Seen h c m e) :
    5 ≤ ms.length := by
  obtain ⟨_,_,_,all⟩ := linked base present file ready
  have lower := minimum all full
  rwa [outcomes_length,if_neg (Nat.not_le.mpr touch)] at lower

end AbiLean.PageModes
