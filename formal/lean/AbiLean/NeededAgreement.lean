/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.NeededFiles
import AbiLean.NeededPrefix

/-!
# Agreement on raw files

Unsupported inputs have no answer. A supported binding failure needs no
assumption about the bytes of a callee that will never run. On success we
recover the two selected files and run through both continuations.
-/
namespace AbiLean.NeededFiles
open GnuImage (Raw read)
open NeededMachine (Observation Execution)
open NeededBinding NeededLink

variable {raw : Raw} {fs : List File} {i : Input} {a b : Patch} {o : Observation}

def Ready (i : Input) (ps : List Patch) : Prop :=
  AllFiles i.client i.catalog ∧ AllVersions i.client i.catalog ∧
    Plan (scope (loaded i.client i.catalog)) i.client.imports ps

/-- Static input grammar. The call-site and reader constraints only apply
when all reachable files, versions and resolution obligations are present. -/
def Domain (raw : Raw) (fs : List File) : Prop :=
  ∃ i, Inputs raw fs i ∧
    ∀ ps, Ready i ps → ∃ a b o, ps = [a,b] ∧ Calls i a b o

private theorem finish_returned {t : Outcome} :
    finish i t = some (.returned a b o) ↔ t = .ready [a,b] ∧ Calls i a b o := by
  cases t with
  | ready ps =>
    match ps with
    | [] | [_] | _::_::_::_ => simp [finish]
    | [x,y] =>
      rw [← calls_iff]
      simp [finish,and_assoc]
      constructor
      · rintro ⟨_,ok,rfl,rfl,rfl⟩
        exact ⟨rfl,rfl,ok⟩
      · rintro ⟨rfl,rfl,ok⟩
        exact ⟨_,ok,rfl,rfl,rfl⟩
  | _ => simp [finish]

theorem evaluate_returned :
    evaluate i = some (.returned a b o) ↔ Ready i [a,b] ∧ Calls i a b o := by
  rw [evaluate,finish_returned,ready_iff,Ready]

theorem returned_iff :
    inspect raw fs = some (.returned a b o) ↔
      ∃ i, Inputs raw fs i ∧ Ready i [a,b] ∧ Calls i a b o := by
  simp only [inspect,Option.bind_eq_some,unpack_iff,evaluate_returned]

theorem domain_iff :
    Domain raw fs ↔ ∃ reply, inspect raw fs = some reply := by
  constructor
  · rintro ⟨i,valid,ok⟩
    rw [inspect,unpack_iff.mpr valid,Option.some_bind,evaluate]
    cases eq : link i.client i.catalog with
    | ready ps =>
      obtain ⟨a,b,o,rfl,h⟩ := ok ps (ready_iff.mp eq)
      exact ⟨.returned a b o,finish_returned.mpr ⟨rfl,h⟩⟩
    | _ => exact ⟨_,rfl⟩
  · rintro ⟨reply,h⟩
    obtain ⟨i,valid,ans⟩ := Option.bind_eq_some.mp h
    refine ⟨i,unpack_iff.mp valid,?_⟩
    intro ps ready
    rw [evaluate,ready_iff.mpr ready] at ans
    match ps with
    | [] | [_] | _::_::_::_ => simp [finish] at ans
    | [x,y] =>
      obtain ⟨o,h,_⟩ := Option.map_eq_some.mp ans
      exact ⟨x,y,o,rfl,calls_iff.mp h⟩

def Backed (i : Input) (fs : List File) (p : Patch) (u : Mapped) : Prop :=
  owner i.libs p.target.owner = some u ∧
  ∃ f ∈ fs, ValidFile f u ∧ u.lib.name = p.target.owner ∧
    p.target.sym ∈ u.lib.symbols ∧
    NeededGraph.Reachable (graph i.catalog) i.client.needed p.target.owner

private theorem backed {p : Patch} {u : Mapped} (valid : Inputs raw fs i)
    (ready : Ready i [a,b]) (mem : p ∈ [a,b])
    (first : DsoScope.First (isOwner p.target.owner) i.libs u) : Backed i fs p u := by
  obtain ⟨d,f,got,h⟩ := target_file valid (DsoScope.First.member _ (ready.2.2.2 p mem))
  rw [owner_iff.mpr first] at got
  cases got
  exact ⟨owner_iff.mpr first,f,h⟩

def Placement (a b : Patch) (u v : Mapped) (bias : Biases) : Prop :=
  NeededMachine.Admissible (read u.img) (read v.img) (bias a.target.owner) (bias b.target.owner)

def Runs (i : Input) (a b : Patch) (u v : Mapped) (o : Observation) : Prop :=
  ∀ bias, Placement a b u v bias → ∀ w : DsoCall.Words,
    Execution (read i.app) i.app.entry (read u.img) (read v.img)
      a.request.got b.request.got a.target.sym.value b.target.sym.value
      (bias a.target.owner) (bias b.target.owner) (install bias w [a,b]) o

/-- Existence for the two instruction windows. No premise that a particular
OS allocates a full address space according to this prescription. -/
theorem placement_exists {u v : Mapped}
    (hu : owner i.libs a.target.owner = some u)
    (hv : owner i.libs b.target.owner = some v) : ∃ bias, Placement a b u v bias := by
  refine ⟨fun x => if x = a.target.owner then 0x500000 else 0x600000,?_⟩
  by_cases h : b.target.owner = a.target.owner
  · rw [h,hu] at hv
    cases hv
    simp only [Placement,NeededMachine.Admissible,h,if_true]
    exact ⟨by unfold DsoCall.Bias; decide,by unfold DsoCall.Bias; decide,Or.inr (Or.inr ⟨trivial,trivial⟩)⟩
  · simp only [Placement,NeededMachine.Admissible,if_true,if_neg h]
    exact ⟨by unfold DsoCall.Bias; decide,by unfold DsoCall.Bias; decide,Or.inl (by decide)⟩

theorem execute_calls (valid : Inputs raw fs i) (ready : Ready i [a,b]) (ok : Calls i a b o) :
    ∃ u v, Backed i fs a u ∧ Backed i fs b v ∧
      (∃ bias, Placement a b u v bias) ∧ Runs i a b u v o := by
  obtain ⟨u,v,hu,hv,shape,_⟩ := ok
  refine ⟨u,v,backed valid ready (by simp) hu,backed valid ready (by simp) hv,
    placement_exists (owner_iff.mpr hu) (owner_iff.mpr hv),?_⟩
  intro bias regions w
  have unique := GnuTables.slots_distinct valid.2.1
  rw [← ready.2.2.1,List.map_map] at unique
  have distinct : (slots [a,b]).Nodup := unique
  exact NeededMachine.execute (NeededMachine.check_iff.mpr shape) regions
    (installed bias w distinct (p := a) (by simp)) (installed bias w distinct (p := b) (by simp))

theorem files_to_execution (ok : inspect raw fs = some (.returned a b o)) :
    ∃ i u v, Inputs raw fs i ∧ Ready i [a,b] ∧ Backed i fs a u ∧ Backed i fs b v ∧
      (∃ bias, Placement a b u v bias) ∧ Runs i a b u v o := by
  obtain ⟨i,valid,plan,calls⟩ := returned_iff.mp ok
  obtain ⟨u,v,h⟩ := execute_calls valid plan calls
  exact ⟨i,u,v,valid,plan,h⟩

end AbiLean.NeededFiles
