/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeCheck
import AbiLean.LifetimeRules

/-!
# The concrete meaning of accepting a measured operation log

A first-order relation on concrete executions supplies the specification.
The symbolic list is an output of the checker, never a premise of the
acceptance criterion. Empty and malformed raw logs are rejected.
-/
namespace AbiLean.LifetimeReceipt
open LifetimeVM
open LifetimeRules (Run Reads observe_iff)
open LifetimeLog (Log Images parse operations claimed measure lengths verify)
open LifetimeCheck (Inputs Output Sample Terms execute)
open LifetimeEvidence (Extends fill fill_extends)
open LifetimeSymbolic (sources)

def Certified (fs : Images) (raw : String) :=
  ∃ log, parse raw = some log ∧ ∀ v, Extends (measure fs log) v →
    ∃ t, Reads (lengths fs) v (initial v) (operations log) t (log.filterMap claimed)

variable {size size' : Sizes} {xs ys : List Action} {ts : Terms} {fs : Images}
  {raw : String} {m : Sample}

theorem verify_iff : (∃ ts, verify fs raw = some ts) ↔ Certified fs raw := by
  constructor
  · rintro ⟨ts,pass⟩
    obtain ⟨log,parsed,ok⟩ := Option.bind_eq_some.mp pass
    exact ⟨_,parsed,fun v ext => observe_iff.mp ((LifetimeCheck.check_iff.mp ok).2 v ext)⟩
  · rintro ⟨log,parsed,all⟩
    obtain ⟨ts,ok⟩ := (LifetimeCheck.domain (size := lengths fs) (xs := operations log)
      (fill (measure fs log) 0)).mpr ⟨_,observe_iff.mpr (all _ (fill_extends _ _))⟩
    exact ⟨ts,Option.bind_eq_some.mpr ⟨_,parsed,LifetimeCheck.check_iff.mpr
      ⟨ok,fun v ext => observe_iff.mpr (all v ext)⟩⟩⟩

theorem universal :
    LifetimeCheck.fixes size m xs = some true ↔
      ∃ out, ∀ v, Extends m v → ∃ t, Reads size v (initial v) xs t out := by
  simp only [LifetimeCheck.fixed_iff,observe_iff]

theorem equal :
    LifetimeCheck.compare size size' m xs ys = some true ↔
      ∀ v, Extends m v → ∃ out,
        (∃ t, Reads size v (initial v) xs t out) ∧
        (∃ u, Reads size' v (initial v) ys u out) := by
  simp only [LifetimeCheck.compare_iff,observe_iff]

/-- The symbolic source at each position is the byte chosen by the
actual prefix in the independent transition relation. `none` inside
the list denotes a hole, distinct from running out of observations. -/
theorem indexed (pass : verify fs raw = some ts) :
    ∃ log, parse raw = some log ∧
      ts.length = (LifetimeRules.addresses (operations log)).length ∧
      (∀ k, some k ∈ ts → ∃ b, measure fs log k = some b) ∧
      ∀ v, Extends (measure fs log) v →
        ∃ t, Reads (lengths fs) v (initial v) (operations log) t (log.filterMap claimed) ∧
          LifetimeHandles.Run LifetimeHandles.empty (LifetimeRules.handles (operations log))
            t.handles ∧
          ∀ i atom, ts[i]? = some atom →
            ∃ pre addr post before,
              operations log = pre ++ .read addr :: post ∧
              i = (LifetimeRules.addresses pre).length ∧
              Run (lengths fs) v (initial v) pre before ∧
              peek before addr = atom.map v := by
  obtain ⟨log,parsed,ok⟩ := Option.bind_eq_some.mp pass
  obtain ⟨symbolic,all⟩ := LifetimeCheck.check_iff.mp ok
  obtain ⟨_,record⟩ := observe_iff.mp symbolic
  have rigid : LifetimeCheck.fixes (lengths fs) (measure fs log) (operations log) = some true :=
    LifetimeCheck.fixed_iff.mpr ⟨_,all⟩
  have support : LifetimeEvidence.determined (measure fs log) ts = true := by
    simpa [LifetimeCheck.fixes,symbolic] using rigid
  refine ⟨_,parsed,record.length,LifetimeEvidence.support_iff.mp support,?_⟩
  intro v ext
  obtain ⟨t,reads⟩ := observe_iff.mp (all v ext)
  refine ⟨t,reads,reads.history.project,?_⟩
  intro i atom hit
  apply reads.index_iff.mp
  rw [Option.some.inj ((all v ext).symm.trans (execute symbolic v))]
  simp [LifetimeEvidence.eval,hit]

/-- Omitting even one referenced variable admits two concrete
executions with distinct observations. No other variable changes. -/
theorem necessary (pass : verify fs raw = some ts) {k : Atom}
    (used : some k ∈ ts) (gap : m k = none) :
    ∃ log v w t u p q, parse raw = some log ∧
      Extends m v ∧ Extends m w ∧ (∀ j, j ≠ k → v j = w j) ∧
      Reads (lengths fs) v (initial v) (operations log) t p ∧
      Reads (lengths fs) w (initial w) (operations log) u q ∧ p ≠ q := by
  obtain ⟨log,parsed,ok⟩ := Option.bind_eq_some.mp pass
  have hit := (LifetimeCheck.check_iff.mp ok).1
  obtain ⟨v,w,a,b,same,ne⟩ := LifetimeCheck.omitted hit used gap
  obtain ⟨t,left⟩ := observe_iff.mp (execute hit v)
  obtain ⟨u,right⟩ := observe_iff.mp (execute hit w)
  exact ⟨log,v,w,t,u,_,_,parsed,a,b,same,left,right,
    fun eq => ne (by rw [execute hit,execute hit,eq])⟩

end AbiLean.LifetimeReceipt
