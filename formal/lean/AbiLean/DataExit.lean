/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataContract
import AbiLean.DataBound

/-! The process-exit contract sees only the low nibble of the selected
byte. Its local witness need not contain either full operand. -/
namespace AbiLean.DataExit
open DataFiles DataAgreement DataContract
open RelayFiles (File)
open DataImage (byte)
open NeededMachine (result)

def KeepsExit (h : Host) (c : Option File) (status : Nat) : Prop :=
  ∀ b, DataPlacement.Placed b → ∃ x y, DataRun.Runs h c b x y status

def LowBits (h : Host) (old c : Option File) : Prop :=
  ∃ u f g d t a b, old = some f ∧ c = some g ∧ Primary h u ∧
    Supplied u f d ∧ Supplied u g t ∧ Bound u d ∧ Bound u t ∧
    byte d.img d.info.addend = some a ∧ byte t.img t.info.addend = some b ∧
    a.toNat % 16 ≠ b.toNat % 16

variable {h : Host} {old c : Option File} {x y z : Nat}

theorem keeps_iff (a : Seen h old (.returned x y)) :
    KeepsExit h c (result x y % 256) ↔
      ∃ z, Seen h c (.returned z y) ∧ x % 16 = z % 16 := by
  constructor
  · intro kept
    obtain ⟨b,placed⟩ := DataRun.possible
    obtain ⟨z,v,run⟩ := kept b placed
    obtain ⟨check,exit⟩ := (DataRun.runs_iff placed).mp run
    have seen := inspect_iff.mp check
    cases fixed_second a seen
    exact ⟨z,seen,(DataBound.exit_iff _ _ _).mp exit⟩
  · rintro ⟨z,seen,eq⟩ b placed
    exact ⟨z,y,(DataRun.runs_iff placed).mpr ⟨seen.checked,(DataBound.exit_iff _ _ _).mpr eq⟩⟩

theorem low_iff (a : Seen h old (.returned x y)) (b : Seen h c (.returned z y)) :
    LowBits h old c ↔ x % 16 ≠ z % 16 := by
  obtain ⟨u,f,d,rfl,p,s,bound,first,_⟩ := returned_iff.mp a
  obtain ⟨_,g,t,rfl,q,w,ready,second,_⟩ := returned_iff.mp b
  cases p.unique q
  have ha : byte d.img d.info.addend = some (UInt8.ofNat x) :=
    DataBytes.word_byte s.1.ordered first 0 (by decide)
  have hb : byte t.img t.info.addend = some (UInt8.ofNat z) :=
    DataBytes.word_byte w.1.ordered second 0 (by decide)
  have reduce (v : Nat) : (UInt8.ofNat v).toNat % 16 = v % 16 := by
    rw [UInt8.toNat_ofNat]
    omega
  constructor
  · rintro ⟨_,_,_,_,_,_,_,eq,eq',p',s',w',_,_,left,right,diff⟩
    cases p.unique p'
    cases eq
    cases eq'
    cases s.unique s'
    cases w.unique w'
    cases Option.some.inj (ha.symm.trans left)
    cases Option.some.inj (hb.symm.trans right)
    simpa only [reduce] using diff
  · intro ne
    exact ⟨u,f,g,d,t,_,_,rfl,rfl,p,s,w,bound,ready,ha,hb,by simpa only [reduce]⟩

theorem loss (a : Seen h old (.returned x y)) (dom : Domain h c) :
    ¬ KeepsExit h c (result x y % 256) ↔
      (∃ k ∈ [Cause.dependency,.version,.symbol], Witness h old c k) ∨ LowBits h old c := by
  rw [keeps_iff a,← binary_loss dom]
  by_cases binds : Bindable h c
  · obtain ⟨z,v,seen⟩ := bindable_iff.mp binds
    cases fixed_second a seen
    rw [low_iff a seen,or_iff_right (fun fail => fail binds)]
    constructor
    · exact fun fail eq => fail ⟨z,seen,eq⟩
    · rintro ne ⟨_,other,eq⟩
      cases seen.unique other
      exact ne eq
  · exact iff_of_true (fun ⟨_,hit,_⟩ => binds (bindable_iff.mpr ⟨_,_,hit⟩)) (.inl binds)

end AbiLean.DataExit
