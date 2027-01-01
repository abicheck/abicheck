/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealRun
import AbiLean.SealAccess

/-!
# No later store touches a sealed page

Derive the safety condition from ELF bounds and placement. In particular,
a page can be protected while other objects still have pending stores.
-/
namespace AbiLean.SealRights
open SealScript SealOrder SealLookup SealAccess
open PhaseData (Inputs Valid)
open LiveSpace (Site base lo hi)
open OwnerPlacement (Bases Placed)
open SealDomain (page)
open DataMemory (Apart)

variable {x : Inputs} {b : Bases} {s t : Site} {addr : Nat} {es : Log}

theorem other (placed : Placed b) (different : s ≠ t)
    (lower : base b t + lo t ≤ addr) (upper : addr+8 ≤ base b t + hi t) :
    Apart (page b s) 4096 addr 8 := by
  have size : lo s + 8192 ≤ hi s := by cases s <;> decide
  have dist := LiveSpace.disjoint placed different
  unfold Apart page
  omega

set_option maxHeartbeats 1800000 in
theorem canonical_ok (placed : Placed b) (valid : Valid x) (d : Decisions) :
    Permitted (lock b) (canonical (stages x b d)) := by
  obtain ⟨⟨_,a⟩,⟨_,c⟩,_⟩ := valid
  obtain ⟨al,ah,_,bl,bh,_,_,_,lh,_,_,rh,_⟩ := AliasPlacement.valid a c
  have ma (s : Site) (ne : s ≠ .app) : Apart (page b s) 4096 x.u.frame.left.got 8 :=
    other placed ne (by simp [base,lo]; omega) (by simp [base,hi]; omega)
  have mb (s : Site) (ne : s ≠ .app) : Apart (page b s) 4096 x.u.frame.right.got 8 :=
    other placed ne (by simp [base,lo]; omega) (by simp [base,hi]; omega)
  have r (s : Site) (ne : s ≠ .right) :
      Apart (page b s) 4096 (b.right+x.u.b.request.got) 8 :=
    other placed ne (by simp [base,lo]) (by simp [base,hi]; omega)
  have l (s : Site) (ne : s ≠ .left) :
      Apart (page b s) 4096 (b.left+x.u.a.request.got) 8 :=
    other placed ne (by simp [base,lo]) (by simp [base,hi]; omega)
  have ea (s : Site) (ne : s ≠ .extra) : Apart (page b s) 4096 (b.extra+8192) 8 :=
    other placed ne (by simp [base,lo]) (by simp [base,hi])
  have eb (s : Site) (ne : s ≠ .extra) : Apart (page b s) 4096 (b.extra+8200) 8 :=
    other placed ne (by simp [base,lo]) (by simp [base,hi])
  cases h : x.extra <;> rcases d with ⟨_,_,stop⟩ <;> cases stop <;>
    simp (disch := decide) [stages,checks,emit,SealScript.optional,h,relative,peer,slot,jumpA,jumpB,
      canonical,Permitted,lock,hidden,ma,mb,l,r,ea,eb]

theorem safe (placed : Placed b) (valid : Valid x) (log : Realizes (script b (some x)) es) :
    Permitted (lock b) es :=
  (invariant log).mpr (canonical_ok placed valid _)

end AbiLean.SealRights
