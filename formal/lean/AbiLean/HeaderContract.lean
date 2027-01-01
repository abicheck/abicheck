/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderRaw
import AbiLean.CoverageMaximum

/-!
# From two headers and one client to the general observation contract

Source compatibility observes acceptance only. Rebuilt behavior additionally
observes the entire integer. These rules do not observe a process exit status.
-/
namespace AbiLean.HeaderContract
open CoverageContract CoverageTransfer HeaderRaw
open HeaderClient (Program)
open SourceProjection (Use Env)
open CoverageSource (Input Observation Row active success refusal)

def sees (a : Axis) (e : Env) (u : Use) (t : Observation) :=
  (∃ n, Returns e u n ∧ t = success a [some n]) ∨ (Refuses e u ∧ t = refusal)

def semantics : Semantics Files Unit Row Unit := fun x a d t =>
  active a ∧ ∃ u e, Program x.client u ∧ File (x.atSide d) e ∧ sees a e u t

def graph (x : Files) (i : Input) := project x = some i

def observe (x : Files) := (project x).map CoverageSource.project

variable {x : Files} {i : Input} {a : Axis} {d : Side} {t : Observation}
  {e : Env} {u : Use}

theorem sees_iff :
    sees a e u t ↔
    (CoverageSource.Valid e [u] ∧
     t = success a ([u].map (SourceProjection.read e))) ∨
    ((∃ z ∈ [u], SourceProjection.read e z = none) ∧ t = refusal) := by
  simp only [sees,returns_iff,refuses_iff,CoverageSource.Valid,List.mem_singleton,
    forall_eq,exists_eq_left,List.map_cons,List.map_nil]
  cases SourceProjection.read e u <;> simp

theorem Ready.side {b : Env} (ok : HeaderRaw.Ready x u e b) (d : Side) :
    File (x.atSide d) (CoverageSource.env ⟨e,b,[u]⟩ d) := by
  cases d
  · exact ok.2.1
  · exact ok.2.2

theorem observations (ok : graph x i) :
    semantics x a d t ↔ CoverageSource.semantics i a d t := by
  obtain ⟨left,right,us⟩ := i
  obtain ⟨⟨z,ready,rfl⟩,_⟩ := project_iff.mp ok
  have src := Ready.side ready d
  constructor
  · rintro ⟨on,v,env,client,file,seen⟩
    cases ready.1.unique client
    cases src.unique file
    exact ⟨on,sees_iff.mp seen⟩
  · rintro ⟨on,ans⟩
    exact ⟨on,z,_,ready.1,src,sees_iff.mpr ans⟩

theorem translation : Translation Domain semantics graph CoverageSource.semantics := by
  exact domain_iff.mpr fun _ hx => ⟨input_iff.mp hx,fun _ ok _ _ _ => observations ok⟩

theorem reached (h : Reached Domain graph i) : CoverageSource.Domain i := by
  obtain ⟨x,_,yes⟩ := h
  exact (project_iff.mp yes).2

theorem tables : Translation Domain semantics (fun x y => observe x = some y)
    CoverageSource.model := by
  have next : Translation (Reached Domain graph) CoverageSource.semantics
      CoverageSource.extract CoverageSource.model :=
    domain_iff.mpr fun _ h => domain_iff.mp CoverageSource.translation _ (reached h)
  have joined := compose translation next
  have eq : (fun x y => ∃ i, graph x i ∧ CoverageSource.extract i y) =
      (fun x y => observe x = some y) := by
    funext f y
    apply propext
    rw [observe,Option.map_eq_some']
    exact ⟨fun ⟨i,h,_,g⟩ => ⟨i,h,g.symm⟩,fun ⟨i,h,g⟩ =>
      ⟨i,h,(project_iff.mp h).2,g.symm⟩⟩
  exact eq ▸ joined

theorem certified (p : Policy Files) :
    CoverageMaximum.Certified Domain semantics (fun x y => observe x = some y)
      CoverageSource.model p := by
  apply CoverageMaximum.finite tables
  rintro _ _ _ _ _ ⟨_,_,_,_,_,⟨_,_,rfl⟩ | ⟨_,rfl⟩⟩ <;> exact ⟨_,_,rfl⟩

def keep (ch : Axis) : Policy Files := fun _ z d => z = ch ∧ d = .preserve

theorem preserve_iff (ok : graph x i) :
    Compatible semantics (keep a) x ↔
      Compatible CoverageSource.semantics (CoverageSource.preserve a) i := by
  simp only [Compatible,keep,CoverageSource.preserve,Includes,observations ok]

theorem source_iff (ok : graph x i) :
    Compatible semantics (keep .source) x ↔
      SourceProjection.verdict i.old i.new i.uses ≠ .rejects :=
  (preserve_iff ok).trans (CoverageSource.source_iff (project_iff.mp ok).2)

theorem rebuilt_iff (ok : graph x i) :
    Compatible semantics (keep .rebuiltBehavior) x ↔
      SourceProjection.verdict i.old i.new i.uses = .accepts :=
  (preserve_iff ok).trans (CoverageSource.rebuilt_iff (project_iff.mp ok).2)

end AbiLean.HeaderContract
