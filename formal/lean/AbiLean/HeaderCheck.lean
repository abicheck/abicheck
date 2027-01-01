/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderWitness

/-!
# Executable verdict with a semantic certificate for a single client

No result means the input is unsupported or the old client did not
meet the contract. A supported report with no new integer is a source
rejection. Success and equality are separate observations.
-/
namespace AbiLean.HeaderCheck
open HeaderRaw HeaderWitness
open CoverageTransfer (Compatible)
open HeaderContract (semantics keep)
open SourceProjection (Env Use Mechanism mechanisms)

structure Report where
  before : Int
  after : Option Int
  site : Option Site
  deriving DecidableEq, Repr

def inspect (x : Files) : Option Report := do
  let i ← decode x
  let [u] := i.uses | none
  let n ← SourceProjection.read i.old u
  return ⟨n,SourceProjection.read i.new u,why i.new u n⟩

def Answer (e : Env) (u : Use) : Option Int → Prop
  | some n => Returns e u n
  | none => Refuses e u

def Reason (e : Env) (u : Use) (n : Int) : Option Site → Prop
  | some w => Witness e u n w
  | none => Returns e u n

def Checked (x : Files) (r : Report) :=
  ∃ u a b, Ready x u a b ∧ Returns a u r.before ∧
    Answer b u r.after ∧ Reason b u r.before r.site

variable {x : Files} {r : Report} {u : Use} {a b : Env} {n : Int}

theorem reason_iff {w} : Reason b u n w ↔ why b u n = w := by
  cases w
  · exact kept_iff.symm
  · exact why_iff.symm

theorem answer_iff {z} : Answer b u z ↔ SourceProjection.read b u = z := by
  cases z
  · exact refuses_iff
  · exact returns_iff

theorem run (ok : Ready x u a b) :
    inspect x = (SourceProjection.read a u).map (fun old =>
      ⟨old,SourceProjection.read b u,why b u old⟩) := by
  have eq : decode x = some ⟨a,b,[u]⟩ := decode_iff.mpr ⟨u,ok,rfl⟩
  simp [inspect,eq]
  cases SourceProjection.read a u <;> rfl

theorem inspect_iff : inspect x = some r ↔ Checked x r := by
  constructor
  · intro h
    cases checked : decode x with
    | none => simp [inspect,checked] at h
    | some i =>
      obtain ⟨u,ok,_⟩ := decode_iff.mp checked
      rw [run ok] at h
      obtain ⟨n,read,rfl⟩ := Option.map_eq_some'.mp h
      exact ⟨u,_,_,ok,returns_iff.mpr read,answer_iff.mpr rfl,reason_iff.mpr rfl⟩
  · rintro ⟨u,a,b,ok,old,out,why⟩
    rw [run ok,returns_iff.mp old,answer_iff.mp out,Option.map,reason_iff.mp why]

theorem supported_iff : Domain x ↔ ∃ r, inspect x = some r := by
  constructor
  · rintro ⟨u,a,b,n,ok,old⟩
    rw [run ok,returns_iff.mp old]
    exact ⟨_,rfl⟩
  · rintro ⟨r,hit⟩
    obtain ⟨u,a,b,ok,old,_⟩ := inspect_iff.mp hit
    exact ⟨_,_,_,_,ok,old⟩

theorem project_ready (ok : Ready x u a b) (old : Returns a u n) :
    project x = some ⟨a,b,[u]⟩ := by
  refine project_iff.mpr ⟨⟨u,ok,rfl⟩,?_⟩
  intro v mem
  obtain rfl := List.mem_singleton.mp mem
  exact Option.ne_none_iff_exists'.mpr ⟨_,returns_iff.mp old⟩

theorem source (ok : Checked x r) :
    Compatible semantics (keep .source) x ↔ r.after ≠ none := by
  obtain ⟨u,a,b,h,old,after,_⟩ := ok
  rw [HeaderContract.source_iff (project_ready h old)]
  simp only [SourceProjection.verdict,Ne,ApiBasis.rebuilt_rejects_iff]
  simp [answer_iff.mp after]

theorem behavior (ok : Checked x r) :
    Compatible semantics (keep .rebuiltBehavior) x ↔ r.after = some r.before := by
  obtain ⟨u,a,b,h,old,after,_⟩ := ok
  have pr := project_ready h old
  rw [HeaderContract.rebuilt_iff pr,SourceProjection.verdict,
    ApiBasis.rebuilt_accepts_iff _ _ _ (project_iff.mp pr).2]
  simp [returns_iff.mp old,answer_iff.mp after,eq_comm]

theorem explained (ok : Checked x r) :
    (¬ Compatible semantics (keep .rebuiltBehavior) x ↔ ∃ w, r.site = some w) ∧
    (¬ Compatible semantics (keep .source) x ↔
      ∃ w, r.site = some w ∧ w.cause ≠ .changedInteger) := by
  rw [source ok,behavior ok]
  obtain ⟨u,a,b,h,old,after,reason⟩ := ok
  rw [← answer_iff.mp after]
  cases site : r.site with
  | none =>
    rw [site] at reason
    have same := returns_iff.mp (show Returns b u r.before from reason)
    simp [same]
  | some w =>
    rw [site] at reason
    have fault : Witness b u r.before w := reason
    have info := fault.sound.2.sound
    simp [info.1,info.2]

def Local (x : Files) (w : Site) :=
  ∃ u a b n, Ready x u a b ∧ Returns a u n ∧ Witness b u n w

theorem local_iff {w : Site} :
    Local x w ↔ ∃ r, inspect x = some r ∧ r.site = some w := by
  constructor
  · rintro ⟨u,a,b,n,ok,old,witness⟩
    rw [run ok,returns_iff.mp old,Option.map,why_iff.mpr witness]
    exact ⟨_,rfl,rfl⟩
  · rintro ⟨r,pass,eq⟩
    obtain ⟨u,a,b,ok,old,_,why⟩ := inspect_iff.mp pass
    rw [eq] at why
    exact ⟨_,_,_,_,ok,old,why⟩

theorem unique {w z} (first : Local x w) (second : Local x z) : w = z := by
  obtain ⟨_,e,w⟩ := local_iff.mp first
  obtain ⟨_,f,z⟩ := local_iff.mp second
  cases Option.some.inj (e.symm.trans f)
  exact Option.some.inj (w.symm.trans z)

theorem complete (domain : Domain x) :
    (¬ Compatible semantics (keep .rebuiltBehavior) x ↔
      ∃ w, w.cause ∈ mechanisms ∧ Local x w) ∧
    (¬ Compatible semantics (keep .source) x ↔
      ∃ w, w.cause ∈ mechanisms ∧ w.cause ≠ .changedInteger ∧ Local x w) := by
  obtain ⟨r,h⟩ := supported_iff.mp domain
  have obs := explained (inspect_iff.mp h)
  simp only [obs.1,obs.2,local_iff,h,Option.some.injEq,exists_eq_left',
    SourceProjection.mechanisms_complete,true_and]
  simp [and_comm]

/-- A label is mandatory as soon as a checked input exhibits it.
The native certificate applies this to all five labels. -/
theorem necessary {labels : List Mechanism} {w : Site}
    (covers : ∀ f s, Domain f → Local f s → s.cause ∈ labels)
    (hit : inspect x = some r) (site : r.site = some w) : w.cause ∈ labels :=
  covers x w (supported_iff.mpr ⟨_,hit⟩) (local_iff.mpr ⟨_,hit,site⟩)

end AbiLean.HeaderCheck
