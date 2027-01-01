/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageModel
import AbiLean.DataBytes

/-!
# First discrepancy for a replacement under a page policy

Start from a successful normal run of the fixed host. Distinguish lookup
failure, the first blocked byte of a machine read, and the first changed
byte among two accessible operands. Byte indices are relative to each
operand even when the two link addresses differ.
-/
namespace AbiLean.PageContract
open DataFiles (Host Base Primary Data)
open PageFiles (Supplied)
open PageModel (Mode normal policy Domain Event Access Seen)
open PageRead (Denial First Allowed)
open PageImage (byte)
open DataAgreement (Bound Right)
open DataMemory (load encode)
open DataBytes (Digit)
open RelayFiles (File)
open DataLink (world)

def Keeps (h : Host) (c : Option File) (m : Mode) (x y : Nat) :=
  Seen h c m (.ran (.returned x y (NeededMachine.result x y % 256)))

inductive Cause where
  | dependency
  | version
  | symbol
  | slot (why : Denial)
  | operand (index : Fin 4) (why : Denial)
  | field (index : Fin 4)
  deriving Repr, DecidableEq

def catalog : List Cause :=
  [.dependency,.version,.symbol,.slot .protectedPage,.slot .unmapped,
   .operand 0 .protectedPage,.operand 1 .protectedPage,
   .operand 2 .protectedPage,.operand 3 .protectedPage,
   .operand 0 .unmapped,.operand 1 .unmapped,.operand 2 .unmapped,.operand 3 .unmapped,
   .field 0,.field 1,.field 2,.field 3]

theorem size : catalog.length = 17 ∧ catalog.Nodup := by decide

theorem member (k : Cause) : k ∈ catalog := by
  cases k with
  | slot r => cases r <;> decide
  | operand i r =>
    cases r
    · exact (show ∀ j : Fin 4, Cause.operand j .unmapped ∈ catalog by decide) i
    · exact (show ∀ j : Fin 4, Cause.operand j .protectedPage ∈ catalog by decide) i
  | field i => exact (show ∀ j : Fin 4, Cause.field j ∈ catalog by decide) i
  | _ => decide

def Changed (d t : Data) (i : Fin 4) : Prop :=
  (∀ j : Fin 4, j.val < i.val →
     byte d.img (d.info.addend+j.val) = byte t.img (t.info.addend+j.val)) ∧
  byte d.img (d.info.addend+i.val) ≠ byte t.img (t.info.addend+i.val)

inductive Witness (h : Host) (old c : Option File) (m : Mode) : Cause → Prop
  | dependency {u} (base : Primary h u) (absent : c = none)
      (fail : RelayLink.Failure (world u none) .dependency) :
      Witness h old c m .dependency
  | version {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (fail : RelayLink.Failure (world u (some d)) .versionAdmission) :
      Witness h old c m .version
  | symbol {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (fail : RelayLink.Failure (world u (some d)) .name) :
      Witness h old c m .symbol
  | slot {u f d r} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (ready : Bound u d) (first : First (policy m 0) d.slot.value 8 0 r) :
      Witness h old c m (.slot r)
  | operand {u f d i r} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (ready : Bound u d) (ptr : Allowed (policy m 0) d.slot.value 8)
      (first : First (policy m 0) d.info.addend 4 i.val r) :
      Witness h old c m (.operand i r)
  | field {u f g d t i} (base : Primary h u) (source : old = some f) (present : c = some g)
      (a : Supplied u f d) (b : Supplied u g t) (before : Bound u d) (after : Bound u t)
      (ptr : Allowed (policy m 0) t.slot.value 8) (data : Allowed (policy m 0) t.info.addend 4)
      (diff : Changed d t i) :
      Witness h old c m (.field i)

/-- A numerical check on an observed event. -/
def At (x : Nat) : Event → Cause → Prop
  | .dependency, .dependency => True
  | .version, .version => True
  | .symbol, .symbol => True
  | .ran (.fault pc _ j r), .slot s => pc = 7 ∧ j = 0 ∧ r = s
  | .ran (.fault pc _ j r), .operand i s => pc = 10 ∧ j = i.val ∧ r = s
  | .ran (.returned z ..), .field i => Digit x z i
  | _, _ => False

instance (x : Nat) (e : Event) (k : Cause) : Decidable (At x e k) := by
  cases e with
  | ran o => cases o <;> cases k <;> unfold At <;> infer_instance
  | _ => cases k <;> unfold At <;> infer_instance

variable {h : Host} {old c : Option File} {m : Mode} {x y z : Nat} {k l : Cause}
  {e : Event} {u : Base} {f g : File} {d t : Data} {i : Fin 4} {r : Denial}

theorem Changed.sources (diff : Changed d t i) (a : Supplied u f d) (b : Supplied u g t) :
    ∃ v w, PageImage.Source d.img (d.info.addend+i.val) v ∧
      PageImage.Source t.img (t.info.addend+i.val) w ∧ v ≠ w := by
  obtain ⟨v,hv⟩ := Option.ne_none_iff_exists'.mp (a.total i.val i.isLt)
  obtain ⟨w,hw⟩ := Option.ne_none_iff_exists'.mp (b.total i.val i.isLt)
  exact ⟨v,w,a.1.byte_iff.mp hv,b.1.byte_iff.mp hw,
    fun eq => diff.2 (hv.trans (eq ▸ hw.symm))⟩

theorem changed_iff (a : load (byte d.img) d.info.addend 4 = some x)
    (b : load (byte t.img) t.info.addend 4 = some z) :
    Changed d t i ↔ Digit x z i := by
  have first (j : Fin 4) : byte d.img (d.info.addend+j.val) = (encode x 4)[j.val]? :=
    PageRead.load_contains a _ (by rw [DataMemory.encode_length]; exact j.isLt)
  have second (j : Fin 4) : byte t.img (t.info.addend+j.val) = (encode z 4)[j.val]? :=
    PageRead.load_contains b _ (by rw [DataMemory.encode_length]; exact j.isLt)
  simp only [Changed,Digit,first,second]

private theorem slot_policy (file : Supplied u f d) (m : Mode) (j : Nat) (lt : j < 8) :
    policy m 0 (d.slot.value+j) = m.slot := by
  obtain ⟨lo,hi,_⟩ := file.slot
  exact if_pos (by omega)

private theorem slot_iff (file : Supplied u f d) :
    First (policy m 0) d.slot.value 8 0 r ↔ m.slot = some r := by
  rw [PageRead.first_zero,show policy m 0 d.slot.value = m.slot from slot_policy file m 0 (by decide)]

private theorem open_iff (file : Supplied u f d) :
    Allowed (policy m 0) d.slot.value 8 ↔ m.slot = none :=
  ⟨fun a => (slot_policy file m 0 (by decide)).symm.trans (a 0 (by decide)),
    fun eq j lt => (slot_policy file m j lt).trans eq⟩

private theorem previous (a : Keeps h old normal x y) :
    ∃ u f d, Primary h u ∧ old = some f ∧ Supplied u f d ∧ Bound u d ∧
      load (byte d.img) d.info.addend 4 = some x ∧ Right u y := by
  cases a with
  | ran base eq file linked access =>
    cases access with
    | returned _ _ left right => exact ⟨_,_,_,base,eq,file,linked,left,right⟩

theorem witness_iff (a : Keeps h old normal x y) (b : Seen h c m e) :
    Witness h old c m k ↔ At x e k := by
  constructor
  · intro w
    cases w with
    | dependency base eq fail =>
      cases b.unique (.dependency base eq fail)
      trivial
    | version base eq file fail =>
      cases b.unique (.version base eq file fail)
      trivial
    | symbol base eq file fail =>
      cases b.unique (.symbol base eq file fail)
      trivial
    | slot base eq file ready first =>
      cases b.unique (.ran base eq file ready (.slot ((slot_iff file).mp first)))
      exact ⟨rfl,rfl,rfl⟩
    | operand base eq file ready ptr first =>
      cases b.unique (.ran base eq file ready (.operand ((open_iff file).mp ptr) first))
      exact ⟨rfl,rfl,rfl⟩
    | field base source eq aa bb _ ready ptr data diff =>
      obtain ⟨_,_,_,host,origin,original,_,left,_⟩ := previous a
      cases host.unique base
      cases Option.some.inj (origin.symm.trans source)
      cases original.unique aa
      obtain ⟨_,new⟩ := PageRead.load_exists bb.total
      obtain ⟨_,right⟩ := host.operand
      cases b.unique (.ran host eq bb ready (.returned ((open_iff bb).mp ptr) data new right))
      exact (changed_iff left new).mp diff
  · cases b with
    | dependency base eq fail =>
      cases k <;> simp [At]
      exact .dependency base eq fail
    | version base eq file fail =>
      cases k <;> simp [At]
      exact .version base eq file fail
    | symbol base eq file fail =>
      cases k <;> simp [At]
      exact .symbol base eq file fail
    | ran base eq file ready access =>
      cases access with
      | slot closed =>
        cases k <;> simp [At]
        rintro rfl
        exact .slot base eq file ready ((slot_iff file).mpr closed)
      | operand opened first =>
        cases k <;> simp [At]
        rintro rfl rfl
        exact .operand base eq file ready ((open_iff file).mpr opened) first
      | returned opened data left _ =>
        cases k <;> simp only [At] <;> try exact False.elim
        intro digit
        obtain ⟨_,_,_,host,origin,original,linked,before,_⟩ := previous a
        cases host.unique base
        exact .field host origin eq original file linked ready ((open_iff file).mpr opened)
          data ((changed_iff before left).mpr digit)

private theorem earliest (f g : Nat → Option UInt8) (n : Nat)
    (ne : ¬ ∀ j < n, f j = g j) :
    ∃ i < n, (∀ j < i, f j = g j) ∧ f i ≠ g i := by
  induction n with
  | zero => exact False.elim (ne (by simp))
  | succ n ih =>
    by_cases prior : ∀ j < n, f j = g j
    · refine ⟨n,Nat.lt_succ_self _,prior,fun eq => ne ?_⟩
      intro j lt
      rcases Nat.lt_or_eq_of_le (Nat.le_of_lt_succ lt) with earlier | rfl
      · exact prior j earlier
      · exact eq
    · obtain ⟨i,lt,rest⟩ := ih prior
      exact ⟨i,Nat.lt_succ_of_lt lt,rest⟩

theorem loss (a : Keeps h old normal x y) (dom : Domain h c) :
    ¬ Keeps h c m x y ↔ ∃ k ∈ catalog, Witness h old c m k := by
  constructor
  · intro fail
    obtain ⟨_,b⟩ := dom.total m
    cases b with
    | dependency base eq err => exact ⟨_,member _,.dependency base eq err⟩
    | version base eq file err => exact ⟨_,member _,.version base eq file err⟩
    | symbol base eq file err => exact ⟨_,member _,.symbol base eq file err⟩
    | ran base eq file ready access =>
      cases access with
      | slot closed =>
        exact ⟨_,member _,.slot base eq file ready ((slot_iff file).mpr closed)⟩
      | operand opened first =>
        exact ⟨.operand ⟨_,first.1⟩ _,member _,
          .operand base eq file ready ((open_iff file).mpr opened) first⟩
      | @returned z r opened allow left right =>
        obtain ⟨_,_,_,host,origin,original,linked,before,second⟩ := previous a
        cases host.unique base
        have ne : x ≠ z := by
          rintro rfl
          cases Option.some.inj (second.symm.trans right)
          exact fail (.ran host eq file ready (.returned opened allow left right))
        obtain ⟨j,lt,prior,diff⟩ := earliest _ _ 4
          (fun same => ne ((DataBytes.load_eq_iff before left).mpr same))
        exact ⟨.field ⟨j,lt⟩,member _,.field host origin eq original file linked ready
          ((open_iff file).mpr opened) allow ⟨fun i => prior i.val,diff⟩⟩
  · rintro ⟨k,_,w⟩ kept
    have mark := (witness_iff a kept).mp w
    cases k <;> simp [At,Digit] at mark

private theorem digit_unique {j : Fin 4} (a : Digit x z i) (b : Digit x z j) : i = j := by
  have lo : ¬ i.val < j.val := fun lt => a.2 (b.1 i lt)
  have hi : ¬ j.val < i.val := fun lt => b.2 (a.1 j lt)
  exact Fin.ext (by omega)

theorem At.unique (a : At x e k) (b : At x e l) : k = l := by
  cases e with
  | ran o =>
    cases o with
    | returned =>
      cases k <;> simp only [At] at a <;> try contradiction
      cases l <;> simp only [At] at b <;> try contradiction
      exact congrArg Cause.field (digit_unique a b)
    | fault =>
      cases k <;> simp only [At] at a <;> try contradiction
      all_goals cases l <;> simp only [At] at b <;> try contradiction
      · exact congrArg Cause.slot (a.2.2.symm.trans b.2.2)
      · omega
      · omega
      · cases Fin.ext (a.2.1.symm.trans b.2.1)
        rw [a.2.2.symm.trans b.2.2]
  | _ =>
    cases k <;> simp only [At] at a <;> try contradiction
    cases l <;> simp only [At] at b <;> try contradiction
    rfl

theorem unique (a : Keeps h old normal x y) (dom : Domain h c)
    (wk : Witness h old c m k) (wl : Witness h old c m l) : k = l := by
  obtain ⟨_,b⟩ := dom.total m
  exact At.unique ((witness_iff a b).mp wk) ((witness_iff a b).mp wl)

end AbiLean.PageContract
