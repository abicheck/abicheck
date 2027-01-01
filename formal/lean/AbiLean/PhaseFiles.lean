/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseMachine

/-!
# Recognizing a deployment before the first write

Admissibility speaks about the contents of the selected files, load
ranges, address arithmetic and the layout of segments and tables.
It places no condition on successful binding, calls or returned values.
-/
namespace AbiLean.PhaseFiles
open PhaseData PhaseFrame
open AliasFiles (Host Base Data Primary Supplied)
open RelayFiles (File)
open OwnerPath (Search Chosen select)
open OwnerFiles (Leaf Preload)
open OwnerPlacement (Bases Placed)
open LiveSpace (Site base lo hi)
open DataMemory (Apart)
open LiveTags (segment)

/-- Conditions on physical intervals within one image. -/
def Geometry (x : Inputs) (s : Site) : Prop :=
  ∃ d, segment (image x s) = some d ∧ d.va + d.filesz ≤ ceiling s ∧
    (∀ w ∈ body x s, Apart w.start w.size d.va d.filesz) ∧
    ∀ w ∈ LiveTags.windows (image x s) (body x s),
      lo s ≤ w.start ∧ w.start + w.size ≤ hi s ∧
        ∀ y ∈ LiveLayout.slots x.u s, Apart w.start w.size y 8

def Admitted (x : Inputs) (b : Bases) (z : Nat) :=
  ∀ s ∈ members x, Geometry x s ∧
    PhaseTags.Fits (image x s) (base b s) (debug z s)

theorem guard_iff {x : Inputs} {b : Bases} {z : Nat} :
    guard x b z = true ↔ Admitted x b z := by
  have one (s : Site) : layout x s = true ↔ Geometry x s := by
    unfold layout Geometry LiveTags.windows
    cases segment (image x s) with
    | none => simp only [Bool.false_eq_true,reduceCtorEq,false_and,exists_false]
    | some d =>
      simp only [Bool.and_eq_true,decide_eq_true_eq,List.all_eq_true,
        LiveLayout.guard_iff,LiveTags.includeSegment,Option.some.injEq,Apart]
      constructor
      · rintro ⟨⟨a,c⟩,q⟩; exact ⟨_,rfl,c,q,a⟩
      · rintro ⟨_,rfl,c,q,a⟩; exact ⟨⟨a,c⟩,q⟩
  simp only [PhaseFrame.guard,List.all_eq_true,Bool.and_eq_true,decide_eq_true_eq,one,Admitted]

def preload (u : Base) (g : File) : Option Data := do
  let i ← PageImage.parse g.2
  let t ← AliasTables.ownerData i
  if OwnerModel.Earlier (OwnerModel.requireOf u) (OwnerModel.facts g t 0 0)
    then some t else none

def prior (u : Base) : Option File → Option (Option Data)
  | none => some none
  | some g => some <$> preload u g

def choose (u : Base) (c : Option File) (other : Option Data) (b : Bases) (z : Nat) :
    Option (Option Inputs) := do
  match c with
  | none => return none
  | some f =>
    let d ← AliasFiles.parseData u f
    let x := Inputs.mk u d other
    if guard x b z then some (some x) else none

def parse (h : Host) (s : Search) (pre : Option File) (b : Bases) (z : Nat) :
    Option (Option Inputs) := do
  let u ← AliasFiles.parseBase h
  let other ← prior u pre
  choose u (select s u.need) other b z

/-- A missing required file stops discovery. An invalid present file
has no derivation. In the remaining cases every file is a complete ELF. -/
inductive Selected (h : Host) (s : Search) (pre : Option File) (b : Bases) (z : Nat) :
    Option Inputs → Prop
  | absent {u} (primary : Primary h u) (miss : Chosen s u.need none)
      (valid : ∀ g, pre = some g → ∃ t, Preload u g t) :
      Selected h s pre b z none
  | single {u f d} (primary : Primary h u) (pick : Chosen s u.need (some f))
      (plain : pre = none) (file : Supplied u f d) (adm : Admitted ⟨u,d,none⟩ b z) :
      Selected h s pre b z (some ⟨u,d,none⟩)
  | dual {u f g d t} (primary : Primary h u) (pick : Chosen s u.need (some f))
      (loaded : pre = some g) (file : Supplied u f d) (extra : Preload u g t)
      (adm : Admitted ⟨u,d,some t⟩ b z) :
      Selected h s pre b z (some ⟨u,d,some t⟩)

variable {x : Inputs} {h : Host} {s : Search} {u : Base} {pre : Option File}
  {g : File} {t : Data} {b : Bases} {z : Nat} {r : Option Inputs}

theorem preload_iff : preload u g = some t ↔ Preload u g t := by
  constructor
  · intro hit
    obtain ⟨i,a,hit⟩ := Option.bind_eq_some.mp hit
    obtain ⟨j,c,res⟩ := Option.bind_eq_some.mp hit
    obtain ⟨rfl,valid⟩ := (AliasTables.owner_iff _ _).mp c
    split at res
    · cases res; exact ⟨⟨(PageImage.parse_iff _ _).mp a,valid⟩,by assumption⟩
    · contradiction
  · rintro ⟨⟨profile,typed⟩,ok⟩
    simp only [preload,bind,(PageImage.parse_iff _ _).mpr profile,Option.some_bind,
      (AliasTables.owner_iff _ t).mpr ⟨rfl,typed⟩,if_pos ok]

theorem parse_iff : parse h s pre b z = some r ↔ Selected h s pre b z r := by
  constructor
  · intro hit
    obtain ⟨u,raw,hit⟩ := Option.bind_eq_some.mp hit
    obtain ⟨p,early,hit⟩ := Option.bind_eq_some.mp hit
    have main := AliasFiles.parseBase_iff.mp raw
    cases pick : select s u.need with
    | none =>
      rw [pick] at hit
      cases hit
      refine .absent main (OwnerPath.select_iff.mp pick) ?_
      rintro g rfl
      obtain ⟨_,raw,_⟩ := Option.map_eq_some.mp early
      exact ⟨_,preload_iff.mp raw⟩
    | some f =>
      rw [pick,choose] at hit
      obtain ⟨d,raw,hit⟩ := Option.bind_eq_some.mp hit
      have file := AliasFiles.parseData_iff.mp raw
      change (if guard ⟨u,d,p⟩ b z then some (some (Inputs.mk u d p)) else none) = some r at hit
      by_cases ok : guard ⟨u,d,p⟩ b z = true
      · rw [if_pos ok] at hit
        cases hit
        cases pre with
        | none =>
          cases early
          exact .single main (OwnerPath.select_iff.mp pick) rfl file (guard_iff.mp ok)
        | some g =>
          obtain ⟨_,obj,eq⟩ := Option.map_eq_some.mp early
          cases eq
          exact .dual main (OwnerPath.select_iff.mp pick) rfl file
            (preload_iff.mp obj) (guard_iff.mp ok)
      · rw [if_neg ok] at hit; contradiction
  · intro hit
    cases hit with
    | absent primary miss valid =>
      simp only [parse,bind,AliasFiles.parseBase_iff.mpr primary,Option.some_bind,
        OwnerPath.select_iff.mpr miss]
      cases pre with
      | none => rfl
      | some g =>
        obtain ⟨_,obj⟩ := valid g rfl
        simp only [prior,preload_iff.mpr obj,Option.map_some,Option.some_bind]
        rfl
    | single primary pick plain file adm =>
      simp only [parse,bind,AliasFiles.parseBase_iff.mpr primary,Option.some_bind,
        OwnerPath.select_iff.mpr pick,plain,prior,choose,AliasFiles.parseData_iff.mpr file,
        guard_iff.mpr adm,if_true]
    | dual primary pick loaded file extra adm =>
      simp only [parse,bind,AliasFiles.parseBase_iff.mpr primary,Option.some_bind,
        OwnerPath.select_iff.mpr pick,loaded,prior,preload_iff.mpr extra,Option.map_some,
        choose,AliasFiles.parseData_iff.mpr file,guard_iff.mpr adm,if_true]

theorem Selected.safe (a : Selected h s pre b z (some x)) (placed : Placed b) :
    Safe x b z := by
  cases a with
  | single primary _ _ file adm => exact ⟨PhaseData.single primary file,placed,guard_iff.mpr adm⟩
  | dual primary _ _ file extra adm => exact ⟨PhaseData.dual primary file extra,placed,guard_iff.mpr adm⟩

end AbiLean.PhaseFiles
