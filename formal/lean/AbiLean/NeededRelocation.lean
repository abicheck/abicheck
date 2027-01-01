/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.NeededAgreement

/-!
# From the on-disk PLT tails to relocated execution or a partial update

Evaluate the eager loader in table order starting with the file image.
Its word memory has an observable frame at every address outside the
committed imports. On rejection the application does not start.
-/
namespace AbiLean.NeededFiles
open GnuImage (Raw read)
open NeededMachine (Observation Execution initial)
open NeededBinding NeededLink NeededPrefix

variable {raw : Raw} {fs : List File} {a b : Patch} {o : Observation}
  {r : Import} {q : Requirement} {name : DsoLoad.Bytes}

def targets (i : Input) := scope (loaded i.client i.catalog)

def relocated (i : Input) (bias : Biases) :=
  run (targets i) bias (initial (read i.app)) i.client.imports

theorem relocation_execution (ok : inspect raw fs = some (.returned a b o)) :
    ∃ i u v, Inputs raw fs i ∧ Ready i [a,b] ∧ Backed i fs a u ∧ Backed i fs b v ∧
    initial (read i.app) a.request.got = some (o.pltA+6) ∧
    initial (read i.app) b.request.got = some (o.pltB+6) ∧
    commit (targets i) i.client.imports = ([a,b],none) ∧
    (∃ bias, Placement a b u v bias) ∧
    ∀ bias, Placement a b u v bias →
      Execution (read i.app) i.app.entry (read u.img) (read v.img)
        a.request.got b.request.got a.target.sym.value b.target.sym.value
        (bias a.target.owner) (bias b.target.owner) (relocated i bias) o ∧
      ∀ addr, addr ∉ slots [a,b] → relocated i bias addr = initial (read i.app) addr := by
  obtain ⟨i,input,ready,calls⟩ := returned_iff.mp ok
  obtain ⟨u,v,hu,hv,placement,exec⟩ := execute_calls input ready calls
  obtain ⟨_,_,_,_,⟨⟨_,_,_,gotA,_⟩,⟨_,_,_,gotB,_⟩,_⟩,_⟩ := calls
  have writes : commit (targets i) i.client.imports = ([a,b],none) := commit_plan.mpr ready.2.2
  refine ⟨i,u,v,input,ready,hu,hv,gotA,gotB,writes,placement,?_⟩
  intro bias fits
  rw [relocated,run_eq_install,writes]
  exact ⟨exec bias fits _,fun addr => untouched bias _ addr⟩

theorem dependency_iff :
    inspect raw fs = some (.dependency name) ↔
    ∃ i, Inputs raw fs i ∧ DsoScope.First (fun y => ¬ Available i.catalog y)
      (NeededGraph.order (graph i.catalog) i.client.needed) name := by
  simp only [inspect,Option.bind_eq_some,unpack_iff,← NeededPrefix.dependency_iff]
  apply exists_congr
  intro i
  apply and_congr_right
  intro _
  unfold evaluate
  cases link i.client i.catalog with
  | ready ps =>
    match ps with
    | [] | [_] | [_,_] | _::_::_::_ => simp [finish]
  | _ => simp [finish]

theorem version_iff :
    inspect raw fs = some (.version q) ↔
    ∃ i, Inputs raw fs i ∧ AllFiles i.client i.catalog ∧
      DsoScope.First (fun v => ¬ Admitted i.client i.catalog v) i.client.requirements q := by
  simp only [inspect,Option.bind_eq_some,unpack_iff,← NeededPrefix.version_iff]
  apply exists_congr
  intro i
  apply and_congr_right
  intro _
  unfold evaluate
  cases link i.client i.catalog with
  | ready ps =>
    match ps with
    | [] | [_] | [_,_] | _::_::_::_ => simp [finish]
  | _ => simp [finish]

theorem symbol_iff :
    inspect raw fs = some (.symbol r) ↔
    ∃ i, Inputs raw fs i ∧ AllFiles i.client i.catalog ∧ AllVersions i.client i.catalog ∧
      ∃ ps, commit (targets i) i.client.imports = (ps,some r) := by
  simp only [inspect,Option.bind_eq_some,unpack_iff,targets,← symbol_prefix_iff]
  apply exists_congr
  intro i
  apply and_congr_right
  intro _
  unfold evaluate
  cases link i.client i.catalog with
  | ready ps =>
    match ps with
    | [] | [_] | [_,_] | _::_::_::_ => simp [finish]
  | _ => simp [finish]

theorem partial_update (ok : inspect raw fs = some (.symbol r)) :
    ∃ i ps pre post, Inputs raw fs i ∧ AllFiles i.client i.catalog ∧ AllVersions i.client i.catalog ∧
      i.client.imports = pre ++ r :: post ∧ Plan (targets i) pre ps ∧ ¬ Supplied i.client i.catalog r ∧
      ∀ bias, (∀ p ∈ ps, relocated i bias p.request.got = some (address bias p.target)) ∧
        (∀ x ∈ r :: post, relocated i bias x.got = initial (read i.app) x.got) ∧
        (∀ addr, addr ∉ slots ps → relocated i bias addr = initial (read i.app) addr) := by
  obtain ⟨i,input,files,versions,ps,stopped⟩ := symbol_iff.mp ok
  obtain ⟨pre,post,split,plan,miss⟩ := commit_error.mp stopped
  have unique := GnuTables.slots_distinct input.2.1
  refine ⟨i,ps,pre,post,input,files,versions,split,plan,
    fun supplied => miss (supplied_iff.mpr supplied),?_⟩
  intro bias
  refine ⟨fun p mem => partial_installed stopped unique bias _ mem,?_,?_⟩
  · intro x mem
    rw [relocated,split]
    rw [split] at unique
    exact unprocessed plan miss unique bias _ mem
  · intro addr outside
    apply frame
    rw [stopped]
    exact outside

end AbiLean.NeededFiles
