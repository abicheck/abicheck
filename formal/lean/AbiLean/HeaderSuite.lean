/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderCheck
import AbiLean.HeaderPaths
import AbiLean.HeaderPrint

/-!
# A complete family of actual clients for a given baseline file

The list is computed from the old header alone. Each member is a
well-formed source file with an old result. For every in-scope candidate
header, passing these tests is equivalent to passing all old-valid
clients in the raw grammar. Repeated paths are harmless.
-/
namespace AbiLean.HeaderSuite
open HeaderRaw HeaderLex HeaderCheck
open HeaderClient (Program legal)
open HeaderPrint (render program)
open HeaderPaths (paths paths_iff)
open SourceProjection (Use Env)
open HeaderContract (semantics keep)
open CoverageTransfer (Compatible)
open CoverageContract (Axis)

def probes (a : Env) := (paths a).filter legal
def clients (a : Env) := (probes a).map render

def axis (values : Bool) := if values then Axis.rebuiltBehavior else .source

def pass (values : Bool) (x : Files) : Bool :=
  (inspect x).any fun r => if values then decide (r.after = some r.before) else r.after.isSome

def all (values : Bool) (old new : Bytes) : Option Bool := do
  let a ← elaborate old
  let _ ← elaborate new
  return (clients a).all fun c => pass values ⟨c,old,new⟩

def Preserves (values : Bool) (old new : Bytes) :=
  ∀ c, Domain ⟨c,old,new⟩ → Compatible semantics (keep (axis values)) ⟨c,old,new⟩

variable {a b : Env} {old new c : Bytes} {u : Use} {values : Bool} {x : Files}

theorem pass_iff (hx : Domain x) :
    pass values x = true ↔ Compatible semantics (keep (axis values)) x := by
  obtain ⟨r,h⟩ := supported_iff.mp hx
  have ok := inspect_iff.mp h
  cases values <;> simp [pass,h,axis,source ok,behavior ok,Option.isSome_iff_ne_none]

theorem member :
    u ∈ probes a ↔ legal u = true ∧ ∃ n, Returns a u n := by
  rw [probes,List.mem_filter,paths_iff,Option.ne_none_iff_exists']
  simp only [returns_iff,and_comm]

theorem usable (before : File old a) (after : File new b) (h : c ∈ clients a) :
    Domain ⟨c,old,new⟩ := by
  obtain ⟨v,visible,rfl⟩ := List.mem_map.mp h
  obtain ⟨ok,n,ret⟩ := member.mp visible
  exact ⟨v,a,b,n,⟨program ok,before,after⟩,ret⟩

/-- The generated source may have different whitespace. It has the
same baseline, replacement and unique first offending position. -/
theorem representative (before : File old a) (after : File new b)
    (input : Domain ⟨c,old,new⟩) :
    ∃ t ∈ clients a, inspect ⟨t,old,new⟩ = inspect ⟨c,old,new⟩ := by
  obtain ⟨v,left,right,n,well,ret⟩ := input
  cases before.unique well.2.1
  cases after.unique well.2.2
  have ok := well.1.2
  refine ⟨render v,List.mem_map.mpr ⟨v,member.mpr ⟨ok,n,ret⟩,rfl⟩,?_⟩
  have fresh : Ready ⟨render v,old,new⟩ v a b := ⟨program ok,before,after⟩
  rw [run fresh,run well]

theorem all_eq (before : File old a) (after : File new b) :
    all values old new = some ((clients a).all fun t => pass values ⟨t,old,new⟩) := by
  simp [all,file_iff.mpr before,file_iff.mpr after]

theorem complete (before : File old a) (after : File new b) :
    all values old new = some true ↔ Preserves values old new := by
  rw [all_eq before after,Option.some.injEq,List.all_eq_true]
  constructor
  · intro every c input
    obtain ⟨t,mem,eq⟩ := representative before after input
    apply (pass_iff input).mp
    simpa only [pass,eq] using every t mem
  · intro every t mem
    have input := usable before after mem
    exact (pass_iff input).mpr (every t input)

theorem supported :
    (∃ answer, all values old new = some answer) ↔
      (∃ a, File old a) ∧ (∃ b, File new b) := by
  constructor
  · rintro ⟨ans,hit⟩
    simp only [all,bind,Option.bind_eq_some,file_iff] at hit
    obtain ⟨a,first,b,second,_⟩ := hit
    exact ⟨⟨a,first⟩,⟨b,second⟩⟩
  · rintro ⟨⟨a,first⟩,⟨b,second⟩⟩
    exact ⟨_,all_eq first second⟩

theorem loss_iff (before : File old a) (after : File new b) :
    ¬ Preserves values old new ↔
    ∃ t ∈ clients a, Domain ⟨t,old,new⟩ ∧
      ¬ Compatible semantics (keep (axis values)) ⟨t,old,new⟩ := by
  constructor
  · intro lost
    exact Classical.byContradiction fun miss => lost ((complete before after).mp (by
      rw [all_eq before after,Option.some.injEq,List.all_eq_true]
      intro t hit
      have hx := usable before after hit
      exact (pass_iff hx).mpr (Classical.byContradiction fun no => miss ⟨t,hit,hx,no⟩)))
  · rintro ⟨t,_,input,loss⟩ preserved
    exact loss (preserved _ input)

end AbiLean.HeaderSuite
