/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.CoverageTransfer
import AbiLean.SourceProjection

/-!
# Two preservation contracts for direct integer reads

The inputs are elaborated lexical environments from `SourceProjection`.
Source support observes acceptance. Rebuilt behavior observes the ordered
integer results when all reads succeed. A failed use rejects the client
before it can emit any values. Neither axis describes frozen binaries.
-/
namespace AbiLean.CoverageSource
open CoverageContract CoverageTransfer SourceProjection

structure Input where
  old : Env
  new : Env
  uses : List Use

def env (x : Input) : Side → Env
  | .old => x.old
  | .replacement => x.new

def Valid (e : Env) (us : List Use) := ∀ u ∈ us, read e u ≠ none

def Domain (x : Input) := Valid x.old x.uses

def active (a : Axis) := a = .source ∨ a = .rebuiltBehavior

def preserve (a : Axis) : Policy Input := fun _ z d => z = a ∧ d = .preserve

abbrev Row := List (Option Int)
abbrev Table := Side → Row
abbrev Observation := Trace Unit Row Unit

/-- The returned vector has no absent entries. The source axis discards it. -/
def success (a : Axis) (xs : Row) : Observation :=
  .finite [] (.returned (if a = .source then [] else xs))

def refusal : Observation := .finite [] (.refused ())

def semantics : Semantics Input Unit Row Unit := fun x a b t =>
  active a ∧ ((Valid (env x b) x.uses ∧ t = success a (x.uses.map (read (env x b)))) ∨
    ((∃ u ∈ x.uses, read (env x b) u = none) ∧ t = refusal))

/-- The extracted rows forget all declaration names and object structure. -/
def project (x : Input) : Table := fun b => x.uses.map (read (env x b))

def extract (x : Input) (y : Table) := Domain x ∧ y = project x

def result (a : Axis) (xs : Row) : Observation :=
  if none ∈ xs then refusal else success a xs

def model : Semantics Table Unit Row Unit := fun y a b t => active a ∧ t = result a (y b)

theorem translation : Translation Domain semantics extract model := by
  apply domain_iff.mpr
  intro x hx
  refine ⟨⟨project x,hx,rfl⟩,?_⟩
  rintro _ ⟨_,rfl⟩ a b t
  have valid : Valid (env x b) x.uses ↔ none ∉ project x b := by
    simp [Valid,project,List.mem_map]
  have invalid : (∃ u ∈ x.uses, read (env x b) u = none) ↔ none ∈ project x b :=
    List.mem_map.symm
  simp only [semantics,model,valid,invalid,result]
  by_cases bad : none ∈ project x b <;> simp [bad] <;> intro _ <;> rfl

variable {x : Input}

theorem transfer_iff (hx : Domain x) (p : Policy Input) :
    ¬ Compatible semantics p x ↔
      ∃ a d t, ∃ k ∈ catalog, Witness model p x (project x) a d t k :=
  transfer translation hx ⟨hx,rfl⟩ p

private theorem compatible_iff (hx : Domain x) {a : Axis} (on : active a) :
    Compatible semantics (preserve a) x ↔
      Valid x.new x.uses ∧ success a (x.uses.map (read x.old)) = success a (x.uses.map (read x.new)) := by
  constructor
  · intro h
    have old : semantics x a .old (success a (x.uses.map (read x.old))) :=
      ⟨on,.inl ⟨hx,rfl⟩⟩
    rcases (h a .preserve ⟨rfl,rfl⟩ _ old).2 with ok | ⟨_,bad⟩
    · exact ok
    · cases bad
  · rintro ⟨valid,eq⟩ _ _ ⟨rfl,rfl⟩ _ ⟨_,⟨_,rfl⟩ | ⟨⟨u,mem,gone⟩,_⟩⟩
    · exact ⟨on,.inl ⟨valid,eq⟩⟩
    · exact absurd gone (hx u mem)

theorem source_iff (hx : Domain x) :
    Compatible semantics (preserve .source) x ↔ verdict x.old x.new x.uses ≠ .rejects := by
  rw [compatible_iff hx (.inl rfl), Ne, verdict, ApiBasis.rebuilt_rejects_iff]
  simp [Valid,success]

theorem rebuilt_iff (hx : Domain x) :
    Compatible semantics (preserve .rebuiltBehavior) x ↔
      verdict x.old x.new x.uses = .accepts := by
  rw [compatible_iff hx (.inr rfl), verdict, ApiBasis.rebuilt_accepts_iff _ _ _ hx]
  simp only [success,reduceCtorEq,if_false,Trace.finite.injEq,End.returned.injEq,
    true_and,List.map_inj_left]
  exact ⟨fun h u hu => (h.2 u hu).symm,
    fun h => ⟨fun u hu => (h u hu).symm ▸ hx u hu,fun u hu => (h u hu).symm⟩⟩

theorem source_loss (hx : Domain x) :
    ¬ Compatible semantics (preserve .source) x ↔
      ∃ u ∈ x.uses, ∃ n, read x.old u = some n ∧
        ∃ m ∈ mechanisms, m ≠ .changedInteger ∧ SourceProjection.Explains x.new u n m := by
  rw [source_iff hx, ← rejects_iff_witness _ _ _ hx]
  simp

theorem rebuilt_loss (hx : Domain x) :
    ¬ Compatible semantics (preserve .rebuiltBehavior) x ↔
      ∃ u ∈ x.uses, ∃ n, read x.old u = some n ∧
        ∃ m ∈ mechanisms, SourceProjection.Explains x.new u n m := by
  rw [rebuilt_iff hx]
  exact break_iff_witness _ _ _ hx

theorem changed_only (hx : Domain x) :
    Compatible semantics (preserve .source) x ∧
    ¬ Compatible semantics (preserve .rebuiltBehavior) x ↔
    verdict x.old x.new x.uses = .differs := by
  rw [source_iff hx, rebuilt_iff hx]
  cases verdict x.old x.new x.uses <;> simp

theorem changed_iff_witness (hx : Domain x) :
    Compatible semantics (preserve .source) x ∧
    ¬ Compatible semantics (preserve .rebuiltBehavior) x ↔
    Valid x.new x.uses ∧ ∃ u ∈ x.uses, ∃ n, read x.old u = some n ∧
      SourceProjection.Explains x.new u n .changedInteger :=
  (changed_only hx).trans (differs_iff_witness _ _ _ hx)

theorem cfg_separates :
    let x : Input := ⟨cfgOld,cfgChanged,[cfgUse]⟩
    Compatible semantics (preserve .source) x ∧
    ¬ Compatible semantics (preserve .rebuiltBehavior) x := by
  intro x
  apply (changed_only (x := x) ?_).mpr
  · decide +kernel
  · intro u hu
    obtain rfl := List.mem_singleton.mp hu
    decide +kernel

/-- Even recording all values in a fixed finite test suite cannot decide
rebuilt preservation for arbitrary future uses. The two extensions agree
on every test and differ on a new use that still compiles on both sides. -/
theorem unseen (e : Env) (tests : List Use) :
    ∃ old new u, (∀ v ∈ tests, read old v = read e v ∧ read new v = read e v) ∧
      Domain ⟨old,new,[u]⟩ ∧ Compatible semantics (preserve .source) ⟨old,new,[u]⟩ ∧
      ¬ Compatible semantics (preserve .rebuiltBehavior) ⟨old,new,[u]⟩ := by
  obtain ⟨old,new,agree,u,ho,hn⟩ := no_uniform_suite e tests
  have hx : Domain ⟨old,new,[u]⟩ := by simp [Domain,Valid,ho]
  refine ⟨old,new,u,agree,hx,(changed_only hx).mpr ?_⟩
  simp [verdict,ApiBasis.rebuilt,ho,hn]

end AbiLean.CoverageSource
