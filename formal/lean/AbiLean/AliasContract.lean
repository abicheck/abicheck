/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasAgreement
import AbiLean.DataBytes

/-!
# Losing a successful pair of potentially aliased reads

Binding is checked before access. A read fault is classified at the
first denied byte, even if an earlier call returned a different value.
If both calls return, compare the first operand before the second and
choose the least differing byte within that operand. Both selections
use the same image in each installation.
-/
namespace AbiLean.AliasContract
open AliasFiles (Host Base Data Primary Supplied)
open AliasLink (Bound Version MissingPeer MissingSlot world)
open AliasModel (Seen Access Domain Event success)
open PageModel (Mode normal policy)
open PageRead (Denial Allowed First)
open PageImage (byte)
open DataMemory (load encode)
open DataBytes (Digit)
open RelayFiles (File)

def Keeps (h : Host) (c : Option File) (m : Mode) (x y : Nat) :=
  Seen h c m (success x y)

inductive Cause where
  | dependency
  | version
  | missingPeer
  | missingSlot
  | slot (why : Denial)
  | first (index : Fin 4) (why : Denial)
  | second (index : Fin 4) (why : Denial)
  | fieldA (index : Fin 4)
  | fieldB (index : Fin 4)
  deriving Repr, DecidableEq

def catalog : List Cause :=
  [.dependency,.version,.missingPeer,.missingSlot,.slot .protectedPage,.slot .unmapped,
   .first 0 .protectedPage,.first 1 .protectedPage,.first 2 .protectedPage,.first 3 .protectedPage,
   .first 0 .unmapped,.first 1 .unmapped,.first 2 .unmapped,.first 3 .unmapped,
   .second 0 .protectedPage,.second 1 .protectedPage,.second 2 .protectedPage,.second 3 .protectedPage,
   .second 0 .unmapped,.second 1 .unmapped,.second 2 .unmapped,.second 3 .unmapped,
   .fieldA 0,.fieldA 1,.fieldA 2,.fieldA 3,.fieldB 0,.fieldB 1,.fieldB 2,.fieldB 3]

theorem size : catalog.length = 30 ∧ catalog.Nodup := by decide

theorem member (k : Cause) : k ∈ catalog := by
  cases k with
  | slot r => cases r <;> decide
  | first i r =>
    cases r
    · exact (show ∀ j : Fin 4, Cause.first j .unmapped ∈ catalog by decide) i
    · exact (show ∀ j : Fin 4, Cause.first j .protectedPage ∈ catalog by decide) i
  | second i r =>
    cases r
    · exact (show ∀ j : Fin 4, Cause.second j .unmapped ∈ catalog by decide) i
    · exact (show ∀ j : Fin 4, Cause.second j .protectedPage ∈ catalog by decide) i
  | fieldA i => exact (show ∀ j : Fin 4, Cause.fieldA j ∈ catalog by decide) i
  | fieldB i => exact (show ∀ j : Fin 4, Cause.fieldB j ∈ catalog by decide) i
  | _ => decide

def Changed (d : Data) (p : Nat) (t : Data) (q : Nat) (i : Fin 4) : Prop :=
  (∀ j : Fin 4, j.val < i.val → byte d.img (p+j.val) = byte t.img (q+j.val)) ∧
  byte d.img (p+i.val) ≠ byte t.img (q+i.val)

/-- Both pointer slots share one page. If the first slot is readable,
the second cannot fault on its pointer read. -/
def Accessible (h : Host) (c : Option File) (m : Mode) (d : Data) : Prop :=
  ∃ u f, Primary h u ∧ c = some f ∧ Supplied u f d ∧ Bound u d ∧
    Allowed (policy m 0) 8192 16 ∧ Allowed (policy m 0) d.p 4 ∧ Allowed (policy m 0) d.q 4

inductive Witness (h : Host) (old c : Option File) (m : Mode) : Cause → Prop
  | dependency {u} (base : Primary h u) (absent : c = none)
      (failed : RelayLink.Failure (world u none) .dependency) :
      Witness h old c m .dependency
  | version {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (failed : Version u d) : Witness h old c m .version
  | missingPeer {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (failed : MissingPeer u d) : Witness h old c m .missingPeer
  | missingSlot {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (failed : MissingSlot u d) : Witness h old c m .missingSlot
  | slot {u f d r} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (bound : Bound u d) (denied : First (policy m 0) 8192 8 0 r) :
      Witness h old c m (.slot r)
  | first {u f d i r} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (bound : Bound u d) (slots : Allowed (policy m 0) 8192 16)
      (denied : First (policy m 0) d.p 4 i.val r) :
      Witness h old c m (.first i r)
  | second {u f d i r} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (bound : Bound u d) (slots : Allowed (policy m 0) 8192 16)
      (passed : Allowed (policy m 0) d.p 4) (denied : First (policy m 0) d.q 4 i.val r) :
      Witness h old c m (.second i r)
  | fieldA {d t i} (a : Accessible h old normal d) (b : Accessible h c m t)
      (diff : Changed d d.p t t.p i) : Witness h old c m (.fieldA i)
  | fieldB {d t i} (a : Accessible h old normal d) (b : Accessible h c m t)
      (same : ∀ j < 4, byte d.img (d.p+j) = byte t.img (t.p+j))
      (diff : Changed d d.q t t.q i) : Witness h old c m (.fieldB i)

/-- Check a proposed diagnosis against the numerical event. -/
def At (x y : Nat) : Event → Cause → Prop
  | .dependency, .dependency => True
  | .version, .version => True
  | .missingPeer, .missingPeer => True
  | .missingSlot, .missingSlot => True
  | .first pc addr j r, .slot s => pc = 7 ∧ addr = 8192 ∧ j = 0 ∧ r = s
  | .first pc _ j r, .first i s => pc = 10 ∧ j = i.val ∧ r = s
  | .second _ pc _ j r, .second i s => pc = 10 ∧ j = i.val ∧ r = s
  | .returned z _ _, .fieldA i => Digit x z i
  | .returned z v _, .fieldB i => x = z ∧ Digit y v i
  | _, _ => False

instance (x y : Nat) (e : Event) (k : Cause) : Decidable (At x y e k) := by
  cases e <;> cases k <;> unfold At <;> infer_instance

variable {h : Host} {old c : Option File} {m : Mode} {d t : Data} {i j : Fin 4}
  {p q x y z v : Nat} {e : Event} {k l : Cause} {r : Denial}

theorem slots_iff : Allowed (policy m 0) 8192 16 ↔ m.slot = none := by
  constructor
  · intro a
    exact a 0 (by decide)
  · intro openSlot i lt
    rw [policy,if_pos (by omega),openSlot]

theorem denied_iff : First (policy m 0) 8192 8 0 r ↔ m.slot = some r :=
  PageRead.first_zero

theorem changed_iff (a : load (byte d.img) p 4 = some x)
    (b : load (byte t.img) q 4 = some z) : Changed d p t q i ↔ Digit x z i := by
  have first (j : Fin 4) : byte d.img (p+j.val) = (encode x 4)[j.val]? :=
    PageRead.load_contains a _ (by rw [DataMemory.encode_length]; exact j.isLt)
  have second (j : Fin 4) : byte t.img (q+j.val) = (encode z 4)[j.val]? :=
    PageRead.load_contains b _ (by rw [DataMemory.encode_length]; exact j.isLt)
  simp only [Changed,Digit,first,second]

theorem Accessible.returns (ok : Accessible h c m d) :
    ∃ x y, load (byte d.img) d.p 4 = some x ∧ load (byte d.img) d.q 4 = some y ∧
      Keeps h c m x y := by
  obtain ⟨_,_,base,eq,file,bound,slots,allow,permit⟩ := ok
  obtain ⟨x,left⟩ := PageRead.load_exists file.left
  obtain ⟨y,right⟩ := PageRead.load_exists file.right
  exact ⟨x,y,left,right,.ran base eq file bound
    (.returned (slots_iff.mp slots) allow left permit right)⟩

theorem Accessible.loads (ok : Accessible h c m d) (a : Keeps h c m x y) :
    load (byte d.img) d.p 4 = some x ∧ load (byte d.img) d.q 4 = some y := by
  obtain ⟨_,_,left,right,run⟩ := ok.returns
  cases Seen.unique a run
  exact ⟨left,right⟩

theorem Keeps.accessible (a : Keeps h c m x y) : ∃ d, Accessible h c m d := by
  cases a with
  | ran base eq file bound obs =>
    cases obs with
    | returned openSlot allow _ permit _ =>
      exact ⟨_,_,_,base,eq,file,bound,slots_iff.mpr openSlot,allow,permit⟩

theorem witness_iff (a : Keeps h old normal x y) (b : Seen h c m e) :
    Witness h old c m k ↔ At x y e k := by
  constructor
  · intro w
    cases w with
    | dependency base eq fail =>
      cases b.unique (.absent base eq fail)
      trivial
    | version base eq file fail =>
      cases b.unique (.version base eq file fail)
      trivial
    | missingPeer base eq file fail =>
      cases b.unique (.peer base eq file fail)
      trivial
    | missingSlot base eq file fail =>
      cases b.unique (.slot base eq file fail)
      trivial
    | slot base eq file ready denied =>
      cases b.unique (.ran base eq file ready (.slot (denied_iff.mp denied)))
      exact ⟨rfl,rfl,rfl,rfl⟩
    | first base eq file ready ptr denied =>
      cases b.unique (.ran base eq file ready (.first (slots_iff.mp ptr) denied))
      exact ⟨rfl,rfl,rfl⟩
    | second base eq file ready ptr allow denied =>
      obtain ⟨_,left⟩ := PageRead.load_exists file.left
      cases b.unique (.ran base eq file ready (.second (slots_iff.mp ptr) allow left denied))
      exact ⟨rfl,rfl,rfl⟩
    | fieldA src dst diff =>
      obtain ⟨_,_,left,_,new⟩ := dst.returns
      cases b.unique new
      exact (changed_iff (src.loads a).1 left).mp diff
    | fieldB src dst same diff =>
      obtain ⟨_,_,left,right,new⟩ := dst.returns
      cases b.unique new
      exact ⟨(DataBytes.load_eq_iff (src.loads a).1 left).mpr same,
        (changed_iff (src.loads a).2 right).mp diff⟩
  · cases b with
    | absent base eq err =>
      cases k <;> simp [At]
      exact .dependency base eq err
    | version base eq file err =>
      cases k <;> simp [At]
      exact .version base eq file err
    | peer base eq file err =>
      cases k <;> simp [At]
      exact .missingPeer base eq file err
    | slot base eq file err =>
      cases k <;> simp [At]
      exact .missingSlot base eq file err
    | ran base eq file ready access =>
      cases access with
      | slot closed =>
        cases k <;> simp [At]
        rintro rfl
        exact .slot base eq file ready (denied_iff.mpr closed)
      | first opened denied =>
        cases k <;> simp [At]
        rintro rfl rfl
        exact .first base eq file ready (slots_iff.mpr opened) denied
      | second opened allow _ denied =>
        cases k <;> simp [At]
        rintro rfl rfl
        exact .second base eq file ready (slots_iff.mpr opened) allow denied
      | returned opened allow left permit right =>
        obtain ⟨_,src⟩ := a.accessible
        have dst : Accessible h c m _ :=
          ⟨_,_,base,eq,file,ready,slots_iff.mpr opened,allow,permit⟩
        cases k <;> simp only [At,success] <;> try exact False.elim
        · exact fun diff => .fieldA src dst ((changed_iff (src.loads a).1 left).mpr diff)
        · exact fun diff => .fieldB src dst ((DataBytes.load_eq_iff (src.loads a).1 left).mp diff.1)
            ((changed_iff (src.loads a).2 right).mpr diff.2)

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

private theorem difference (a : load (byte d.img) p 4 = some x)
    (b : load (byte t.img) q 4 = some z) (ne : x ≠ z) : ∃ i, Changed d p t q i := by
  obtain ⟨j,lt,prior,diff⟩ := earliest _ _ 4 (fun same => ne ((DataBytes.load_eq_iff a b).mpr same))
  exact ⟨⟨j,lt⟩,fun i => prior i.val,diff⟩

theorem loss (a : Keeps h old normal x y) (dom : Domain h c) :
    ¬ Keeps h c m x y ↔ ∃ k ∈ catalog, Witness h old c m k := by
  constructor
  · intro fail
    obtain ⟨_,b⟩ := dom.total m
    cases b with
    | absent base eq err => exact ⟨_,member _,.dependency base eq err⟩
    | version base eq file err => exact ⟨_,member _,.version base eq file err⟩
    | peer base eq file err => exact ⟨_,member _,.missingPeer base eq file err⟩
    | slot base eq file err => exact ⟨_,member _,.missingSlot base eq file err⟩
    | @ran _ _ t _ base eq file ready access =>
      cases access with
      | slot closed =>
        exact ⟨_,member _,.slot base eq file ready (denied_iff.mpr closed)⟩
      | first opened denied =>
        exact ⟨.first ⟨_,denied.1⟩ _,member _,
          .first base eq file ready (slots_iff.mpr opened) denied⟩
      | second opened allow _ denied =>
        exact ⟨.second ⟨_,denied.1⟩ _,member _,
          .second base eq file ready (slots_iff.mpr opened) allow denied⟩
      | @returned z w opened allow left permit right =>
        obtain ⟨_,src⟩ := a.accessible
        have dst : Accessible h c m t :=
          ⟨_,_,base,eq,file,ready,slots_iff.mpr opened,allow,permit⟩
        by_cases same : x = z
        · have ne : y ≠ w := by
            rintro rfl
            cases same
            exact fail (.ran base eq file ready (.returned opened allow left permit right))
          obtain ⟨_,diff⟩ := difference (src.loads a).2 right ne
          exact ⟨_,member _,.fieldB src dst ((DataBytes.load_eq_iff (src.loads a).1 left).mp same) diff⟩
        · obtain ⟨_,diff⟩ := difference (src.loads a).1 left same
          exact ⟨_,member _,.fieldA src dst diff⟩
  · rintro ⟨k,_,w⟩ kept
    have hit := (witness_iff a kept).mp w
    cases k <;> simp [At,success,Digit] at hit

private theorem digit_unique (a : Digit x z i) (b : Digit x z j) : i = j := by
  have lo : ¬ i.val < j.val := fun lt => a.2 (b.1 i lt)
  have hi : ¬ j.val < i.val := fun lt => b.2 (a.1 j lt)
  exact Fin.ext (by omega)

private theorem digit_ne (a : Digit x z i) : x ≠ z := by
  rintro rfl
  exact a.2 rfl

theorem At.unique (a : At x y e k) (b : At x y e l) : k = l := by
  cases e with
  | returned =>
    cases k <;> simp only [At] at a <;> try contradiction
    all_goals cases l <;> simp only [At] at b <;> try contradiction
    · exact congrArg Cause.fieldA (digit_unique a b)
    · exact False.elim (digit_ne a b.1)
    · exact False.elim (digit_ne b a.1)
    · exact congrArg Cause.fieldB (digit_unique a.2 b.2)
  | first =>
    cases k <;> simp only [At] at a <;> try contradiction
    all_goals cases l <;> simp only [At] at b <;> try contradiction
    · exact congrArg Cause.slot (a.2.2.2.symm.trans b.2.2.2)
    · omega
    · omega
    · cases Fin.ext (a.2.1.symm.trans b.2.1)
      rw [a.2.2.symm.trans b.2.2]
  | second =>
    cases k <;> simp only [At] at a <;> try contradiction
    cases l <;> simp only [At] at b <;> try contradiction
    cases Fin.ext (a.2.1.symm.trans b.2.1)
    rw [a.2.2.symm.trans b.2.2]
  | _ =>
    cases k <;> simp only [At] at a <;> try contradiction
    cases l <;> simp only [At] at b <;> try contradiction
    rfl

theorem unique (a : Keeps h old normal x y) (dom : Domain h c)
    (wk : Witness h old c m k) (wl : Witness h old c m l) : k = l := by
  obtain ⟨_,b⟩ := dom.total m
  exact At.unique ((witness_iff a b).mp wk) ((witness_iff a b).mp wl)

end AbiLean.AliasContract
