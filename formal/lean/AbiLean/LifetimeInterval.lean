/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeChange
import AbiLean.LifetimeReceipt

/-!
# Explain any two probes at the same address in a checked history

The positions are induced by the operations. Indices into the observations
skip all non-read actions. A witness position is relative to the first
probe in the action sequence, with the probe itself at position zero.
-/
namespace AbiLean.LifetimeInterval
open LifetimeVM
open LifetimeRules (Reads Run addresses)
open LifetimeChange (Cause catalog Witness)
open LifetimeLog (Images Log lengths measure operations claimed parse verify)
open LifetimeEvidence (Extends)

def interval (a : Nat) (between : List Action) :=
  Action.read a :: (between ++ [.read a])

def Explains (sizes : Sizes) (v : Atom → UInt8) (a : Nat) (before between : List Action)
    (i : Nat) (k : Cause) :=
  ∃ s t, Run sizes v (initial v) before s ∧ Run sizes v s (interval a between) t ∧
    Witness sizes v a s (interval a between) t i k

variable {sizes : Sizes} {v : Atom → UInt8} {a : Nat} {before between after : List Action}
  {i j : Nat} {k l : Cause} {u : State UInt8} {out : List (Option UInt8)}

theorem unique (p : Explains sizes v a before between i k)
    (q : Explains sizes v a before between j l) : i = j ∧ k = l := by
  obtain ⟨s,t,pre,r,w⟩ := p
  obtain ⟨s',t',pre',r',w'⟩ := q
  cases pre.unique pre'
  cases r.unique r'
  exact w.unique w'

theorem exact_iff
    (r : Reads sizes v (initial v) (before ++ (interval a between ++ after)) u out) :
    out[(addresses before).length + ((addresses between).length+1)]? ≠
      out[(addresses before).length]? ↔
      ∃ i k, k ∈ catalog ∧ Explains sizes v a before between i k ∧
        ∀ j l, Explains sizes v a before between j l → i = j ∧ k = l := by
  obtain ⟨s,first,rest,start,tail,rfl⟩ := Reads.append_iff.mp r
  obtain ⟨t,middle,last,seg,_,rfl⟩ := Reads.append_iff.mp tail
  have len : middle.length = (addresses between).length+2 := by
    rw [seg.length]
    simp [interval,addresses]
    <;> omega
  rw [← start.length,List.getElem?_append_right (by omega),
    List.getElem?_append_right (Nat.le_refl _),Nat.add_sub_cancel_left,Nat.sub_self,
    List.getElem?_append_left (by omega),List.getElem?_append_left (by omega)]
  rw [LifetimeChange.probes seg]
  constructor
  · rintro ⟨i,k,mem,w,_⟩
    have h : Explains sizes v a before between i k := ⟨s,t,start.history,seg.history,w⟩
    exact ⟨i,k,mem,h,fun _ _ => unique h⟩
  · rintro ⟨i,k,mem,⟨s',t',pre,r',w⟩,_⟩
    cases start.history.unique pre
    cases seg.history.unique r'
    exact ⟨i,k,mem,w,fun _ _ => w.unique⟩

theorem verified {fs : Images} {raw : String} {ts : LifetimeCheck.Terms}
    (pass : verify fs raw = some ts) :
    ∃ log, parse raw = some log ∧
      ∀ v, Extends (measure fs log) v →
      ∀ a before between after, operations log = before ++ (interval a between ++ after) →
      let reads := log.filterMap claimed
      (reads[(addresses before).length + ((addresses between).length+1)]? ≠
        reads[(addresses before).length]? ↔
        ∃ i k, k ∈ catalog ∧ Explains (lengths fs) v a before between i k ∧
          ∀ j l, Explains (lengths fs) v a before between j l → i = j ∧ k = l) := by
  obtain ⟨log,ok,all⟩ := LifetimeReceipt.verify_iff.mp ⟨_,pass⟩
  refine ⟨_,ok,?_⟩
  intro v ext a before between after split
  obtain ⟨_,r⟩ := all v ext
  rw [split] at r
  exact exact_iff r

end AbiLean.LifetimeInterval
