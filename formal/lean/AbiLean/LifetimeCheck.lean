/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeLog

/-!
# Exact decision for finite histories of mapped byte probes

Control flow, address arithmetic, file lengths and the operation order
are fixed independently of the byte assignment. A partial measurement
can constrain the initial bytes and any write. Compare two histories
using a common naming scheme for shared values.
-/
namespace AbiLean.LifetimeCheck
open LifetimeVM
open LifetimeSymbolic (sources substitute)
open LifetimeEvidence (Extends determined robust eval fill fill_extends capture)
open LifetimeLog (Images Log operations lengths measure claimed)

abbrev Inputs := Atom → UInt8
abbrev Sample := Atom → Option UInt8
abbrev Output := List (Option UInt8)
abbrev Terms := List (Option Atom)

variable {size size' : Sizes} {xs ys : List Action} {ts us : Terms} {m : Sample}
  {out : Output} {fs : Images} {log : Log} {raw : String}

theorem execute (ok : sources size xs = some ts) (v : Inputs) :
    observe size v xs = some (eval v ts) := by rw [substitute,ok]; rfl

/-- Admission is independent of the contents, including any values
subsequently missing from the evidence. -/
theorem domain (v : Inputs) :
    (∃ ts, sources size xs = some ts) ↔ ∃ result, observe size v xs = some result := by
  rw [substitute]
  cases sources size xs <;> simp

theorem rejected (v : Inputs) :
    sources size xs = none ↔ observe size v xs = none := by simp [substitute]

def fixes (size : Sizes) (m : Sample) (xs : List Action) :=
  (sources size xs).map (determined m)

def compare (size size' : Sizes) (m : Sample) (xs ys : List Action) : Option Bool := do
  let a ← sources size xs
  let b ← sources size' ys
  return robust m a b

theorem fixed_iff :
    fixes size m xs = some true ↔
      ∃ result, ∀ v, Extends m v → observe size v xs = some result := by
  constructor
  · intro pass
    obtain ⟨ts,ok,all⟩ := Option.map_eq_some'.mp pass
    exact ⟨eval (fill m 0) ts,fun v ext => (execute ok v).trans
      (congrArg some (LifetimeEvidence.determined_iff.mp all _ _ ext (fill_extends _ _)))⟩
  · rintro ⟨result,all⟩
    obtain ⟨ts,ok⟩ := (domain (size := size) (xs := xs) (fill m 0)).mpr
      ⟨result,all _ (fill_extends _ _)⟩
    refine Option.map_eq_some'.mpr ⟨_,ok,LifetimeEvidence.determined_iff.mpr ?_⟩
    intro v w hv hw
    exact Option.some.inj ((execute ok v).symm.trans
      ((all v hv).trans ((all w hw).symm.trans (execute ok w))))

theorem omitted (ok : sources size xs = some ts) {k : Atom}
    (used : some k ∈ ts) (gap : m k = none) :
    ∃ v w, Extends m v ∧ Extends m w ∧ (∀ j, j ≠ k → v j = w j) ∧
      observe size v xs ≠ observe size w xs := by
  obtain ⟨v,w,a,b,same,diff⟩ := LifetimeEvidence.indispensable used gap
  exact ⟨v,w,a,b,same,by rw [execute ok,execute ok]; exact fun eq => diff (Option.some.inj eq)⟩

theorem minimum (ok : sources size xs = some ts) (v : Inputs) :
    Extends (capture v ts) v ∧ fixes size (capture v ts) xs = some true ∧
    ∀ m, Extends m v →
      (fixes size m xs = some true ↔ ∀ k b, capture v ts k = some b → m k = some b) := by
  simpa [fixes,ok] using LifetimeEvidence.minimum v ts

/-- Equality is tested on the observations of both executions. It
can hold even if neither side is individually determined. -/
theorem compare_iff :
    compare size size' m xs ys = some true ↔
      ∀ v, Extends m v → ∃ result,
        observe size v xs = some result ∧ observe size' v ys = some result := by
  constructor
  · intro pass
    obtain ⟨ts,ok,both⟩ := Option.bind_eq_some.mp pass
    obtain ⟨us,next,eq⟩ := Option.bind_eq_some.mp both
    have all := LifetimeEvidence.robust_iff.mp (Option.some.inj eq)
    intro v ext
    exact ⟨_,execute ok v,by rw [execute next,all v ext]⟩
  · intro all
    obtain ⟨result,a,b⟩ := all _ (fill_extends m 0)
    obtain ⟨ts,ok⟩ := (domain (size := size) (xs := xs) (fill m 0)).mpr ⟨_,a⟩
    obtain ⟨us,next⟩ := (domain (size := size') (xs := ys) (fill m 0)).mpr ⟨_,b⟩
    simp only [compare,ok,next,bind,Option.some_bind,pure,Option.pure_def,Option.some.injEq]
    apply LifetimeEvidence.robust_iff.mpr
    intro v ext
    obtain ⟨_,p,q⟩ := all v ext
    rw [execute ok] at p
    rw [execute next] at q
    exact Option.some.inj (p.trans q.symm)

theorem differs (no : compare size size' m xs ys = some false) :
    ∃ v a b, ∃ i : Nat, Extends m v ∧ observe size v xs = some a ∧ observe size' v ys = some b ∧
      a[i]? ≠ b[i]? ∧ ∀ w, Extends m w → ∀ l r,
        observe size w xs = some l → observe size' w ys = some r →
          ∀ j < i, l[j]? = r[j]? := by
  obtain ⟨ts,ok,both⟩ := Option.bind_eq_some.mp no
  obtain ⟨us,next,eq⟩ := Option.bind_eq_some.mp both
  have bad : robust m ts us = false := Option.some.inj eq
  cases h : LifetimeEvidence.mismatch m ts us with
  | none => simp [robust,h] at bad
  | some p =>
    obtain ⟨i,t⟩ := p
    obtain ⟨prefixEq,ne⟩ := LifetimeEvidence.mismatch_spec h
    refine ⟨_,_,_,i,LifetimeEvidence.complete_extends m t,execute ok _,execute next _,ne,?_⟩
    intro w ext l r left right
    cases Option.some.inj ((execute ok w).symm.trans left)
    cases Option.some.inj ((execute next w).symm.trans right)
    exact prefixEq w ext

theorem check_iff :
    LifetimeLog.check fs log = some ts ↔
      sources (lengths fs) (operations log) = some ts ∧
      ∀ v, Extends (measure fs log) v →
        observe (lengths fs) v (operations log) = some (log.filterMap claimed) := by
  let m := measure fs log
  constructor
  · intro pass
    obtain ⟨us,ok,filtered⟩ := Option.bind_eq_some.mp pass
    obtain ⟨good,eq⟩ := Option.ite_none_right_eq_some.mp filtered
    cases Option.some.inj eq
    obtain ⟨rigid,answer⟩ := Bool.and_eq_true_iff.mp good
    refine ⟨ok,fun v ext => ?_⟩
    rw [execute ok,LifetimeEvidence.determined_iff.mp rigid _ _ ext (fill_extends m 0)]
    exact congrArg some (of_decide_eq_true answer)
  · rintro ⟨ok,all⟩
    have rigid : fixes (lengths fs) m (operations log) = some true := fixed_iff.mpr ⟨_,all⟩
    have answer := Option.some.inj ((execute ok (fill m 0)).symm.trans (all _ (fill_extends m 0)))
    simp [fixes,ok] at rigid
    simp [LifetimeLog.check,ok,show measure fs log = m from rfl,rigid,answer]

end AbiLean.LifetimeCheck
