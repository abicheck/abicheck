/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageContract
import AbiLean.PageBound

/-!
# First discrepancy for a previously successful exit

The three loader failures and ten blocked-read causes retain their local
witnesses. For two successful runs only a change to the low nibble of
the first selected byte can change the exit. A fault or rejection has no
successful exit in this observation.
-/
namespace AbiLean.PageExit
open DataFiles (Host Base Data Primary)
open PageFiles (Supplied)
open PageRead (Denial Allowed)
open PageModel (Mode normal policy Seen Event Domain)
open PageContract (Keeps)
open DataAgreement (Bound)
open PageImage (byte)
open NeededMachine (result)
open RelayFiles (File)

def KeepsExit (h : Host) (c : Option File) (m : Mode) (status : Nat) : Prop :=
  ∃ x y, Seen h c m (.ran (.returned x y status))

inductive Cause where
  | dependency
  | version
  | symbol
  | slot (why : Denial)
  | operand (index : Fin 4) (why : Denial)
  | low
  deriving DecidableEq, Repr

def catalog : List Cause :=
  [.dependency,.version,.symbol,.slot .protectedPage,.slot .unmapped,
   .operand 0 .protectedPage,.operand 1 .protectedPage,
   .operand 2 .protectedPage,.operand 3 .protectedPage,
   .operand 0 .unmapped,.operand 1 .unmapped,.operand 2 .unmapped,.operand 3 .unmapped,
   .low]

theorem size : catalog.length = 14 ∧ catalog.Nodup := by decide

theorem member (k : Cause) : k ∈ catalog := by
  cases k with
  | slot r => cases r <;> decide
  | operand i r =>
    cases r
    · exact (show ∀ j : Fin 4, Cause.operand j .unmapped ∈ catalog by decide) i
    · exact (show ∀ j : Fin 4, Cause.operand j .protectedPage ∈ catalog by decide) i
  | _ => decide

def Cause.word : Cause → PageContract.Cause
  | .dependency => .dependency
  | .version => .version
  | .symbol => .symbol
  | .slot why => .slot why
  | .operand i why => .operand i why
  | .low => .field 0

def LowBits (h : Host) (old c : Option File) (m : Mode) : Prop :=
  ∃ u f g d t a b, Primary h u ∧ old = some f ∧ c = some g ∧
    Supplied u f d ∧ Supplied u g t ∧ Bound u d ∧ Bound u t ∧
    m.slot = none ∧ Allowed (policy m 0) t.info.addend 4 ∧
    byte d.img d.info.addend = some a ∧ byte t.img t.info.addend = some b ∧
    a.toNat % 16 ≠ b.toNat % 16

def Witness (h : Host) (old c : Option File) (m : Mode) : Cause → Prop
  | .low => LowBits h old c m
  | k => PageContract.Witness h old c m k.word

def At (x : Nat) (e : Event) : Cause → Prop
  | .low =>
    match e with
    | .ran (.returned z ..) => x % 16 ≠ z % 16
    | _ => False
  | k => PageContract.At x e k.word

instance (x : Nat) (e : Event) (k : Cause) : Decidable (At x e k) := by
  cases k with
  | low =>
    cases e with
    | ran o => cases o <;> unfold At <;> infer_instance
    | _ => unfold At; infer_instance
  | _ => unfold At; infer_instance

variable {h : Host} {old c : Option File} {m previous : Mode} {x y z v : Nat}
  {e : Event} {d : Data} {k l : Cause}

theorem normal_of_success (a : Keeps h old previous x y) : Keeps h old normal x y := by
  cases a with
  | ran base eq file linked access =>
    cases access with
    | returned _ _ left right =>
      exact .ran base eq file linked
        (.returned rfl (by intro i _; simp [policy,normal]) left right)

theorem keeps_iff (a : Keeps h old previous x y) :
    KeepsExit h c m (result x y % 256) ↔
      ∃ z, Keeps h c m z y ∧ x % 16 = z % 16 := by
  constructor
  · rintro ⟨z,w,b⟩
    cases PageBound.fixed_second ⟨_,_,a⟩ ⟨_,_,b⟩
    have same := (PageBound.returns ⟨_,_,b⟩).2
    exact ⟨z,by rwa [same] at b,(DataBound.exit_iff _ _ _).mp same⟩
  · rintro ⟨z,b,eq⟩
    rw [(DataBound.exit_iff _ _ y).mpr eq]
    exact ⟨z,y,b⟩

private theorem head (read : DataMemory.load (byte d.img) d.info.addend 4 = some x) :
    byte d.img d.info.addend = some (UInt8.ofNat x) :=
  PageRead.load_contains read 0 (by rw [DataMemory.encode_length]; decide)

private theorem successful (a : Keeps h old previous x y) :
    ∃ u f d, Primary h u ∧ old = some f ∧ Supplied u f d ∧ Bound u d ∧
      previous.slot = none ∧ Allowed (policy previous 0) d.info.addend 4 ∧
      byte d.img d.info.addend = some (UInt8.ofNat x) := by
  cases a with
  | ran base eq file linked access =>
    cases access with
    | returned openSlot allow left _ =>
      exact ⟨_,_,_,base,eq,file,linked,openSlot,allow,head left⟩

theorem low_iff (a : Keeps h old previous x y) (b : Keeps h c m z v) :
    LowBits h old c m ↔ x % 16 ≠ z % 16 := by
  obtain ⟨u,f,d,base,rfl,source,before,_,_,left⟩ := successful a
  obtain ⟨_,g,t,other,rfl,file,after,ptr,data,right⟩ := successful b
  cases base.unique other
  have reduce (n : Nat) : (UInt8.ofNat n).toNat % 16 = n % 16 := by
    rw [UInt8.toNat_ofNat]
    omega
  constructor
  · rintro ⟨_,_,_,_,_,_,_,p,eq,eq',s,w,_,_,_,_,l,r,diff⟩
    cases base.unique p
    cases eq
    cases eq'
    cases source.unique s
    cases file.unique w
    cases Option.some.inj (left.symm.trans l)
    cases Option.some.inj (right.symm.trans r)
    simpa only [reduce] using diff
  · intro ne
    exact ⟨u,f,g,d,t,_,_,base,rfl,rfl,source,file,before,after,ptr,data,left,right,
      by simpa only [reduce]⟩

private theorem LowBits.success (bits : LowBits h old c m) : ∃ z v, Keeps h c m z v := by
  obtain ⟨_,_,_,_,_,_,_,base,_,present,_,file,_,linked,ptr,data,_⟩ := bits
  obtain ⟨_,left⟩ := PageRead.load_exists file.total
  obtain ⟨_,right⟩ := base.operand
  exact ⟨_,_,.ran base present file linked (.returned ptr data left right)⟩

theorem witness_iff (a : Keeps h old normal x y) (b : Seen h c m e) :
    Witness h old c m k ↔ At x e k := by
  cases k with
  | low =>
    constructor
    · intro bits
      obtain ⟨_,_,new⟩ := LowBits.success bits
      cases b.unique new
      exact (low_iff a new).mp bits
    · cases b with
      | ran base eq file linked access =>
        cases access with
        | returned ptr data left right =>
          exact (low_iff a (.ran base eq file linked (.returned ptr data left right))).mpr
        | _ => exact False.elim
      | _ => exact False.elim
  | _ => exact PageContract.witness_iff a b

/-- A change of the low nibble necessarily changes byte zero. -/
theorem digit (ne : x % 16 ≠ z % 16) : DataBytes.Digit x z 0 := by
  refine ⟨by simp,?_⟩
  intro eq
  have same : UInt8.ofNat x = UInt8.ofNat z := Option.some.inj eq
  have bytes := congrArg UInt8.toNat same
  rw [UInt8.toNat_ofNat,UInt8.toNat_ofNat] at bytes
  omega

theorem At.word (hit : At x e k) : PageContract.At x e k.word := by
  cases k with
  | low =>
    cases e with
    | ran o =>
      cases o with
      | returned => exact digit hit
      | fault => exact False.elim hit
    | _ => exact False.elim hit
  | _ => exact hit

theorem At.unique (a : At x e k) (b : At x e l) : k = l := by
  have eq := PageContract.At.unique a.word b.word
  cases k <;> cases l <;> simp [Cause.word] at eq ⊢ <;> exact eq

theorem loss (a : Keeps h old normal x y) (dom : Domain h c) :
    ¬ KeepsExit h c m (result x y % 256) ↔ ∃ k ∈ catalog, Witness h old c m k := by
  rw [keeps_iff a]
  constructor
  · intro fail
    obtain ⟨e,b⟩ := dom.total m
    have existsCause : ∃ k, At x e k := by
      cases b with
      | dependency => exact ⟨.dependency,trivial⟩
      | version => exact ⟨.version,trivial⟩
      | symbol => exact ⟨.symbol,trivial⟩
      | ran base eq file linked access =>
        cases access with
        | @slot why _ => exact ⟨.slot why,rfl,rfl,rfl⟩
        | @operand j why _ first => exact ⟨.operand ⟨j,first.1⟩ why,rfl,rfl,rfl⟩
        | @returned z w openSlot allow left right =>
          have new : Keeps h c m z w :=
            .ran base eq file linked (.returned openSlot allow left right)
          cases PageBound.fixed_second ⟨_,_,a⟩ ⟨_,_,new⟩
          exact ⟨.low,fun same => fail ⟨z,new,same⟩⟩
    obtain ⟨k,hit⟩ := existsCause
    exact ⟨k,member k,(witness_iff a b).mpr hit⟩
  · rintro ⟨k,_,w⟩ ⟨z,b,eq⟩
    have hit := (witness_iff a b).mp w
    cases k <;> simp [At,Cause.word,PageContract.At,eq] at hit

theorem unique (a : Keeps h old normal x y) (dom : Domain h c)
    (wk : Witness h old c m k) (wl : Witness h old c m l) : k = l := by
  obtain ⟨_,b⟩ := dom.total m
  exact At.unique ((witness_iff a b).mp wk) ((witness_iff a b).mp wl)

/-- An old successful run may itself use a non-default policy. -/
theorem loss_any (a : Keeps h old previous x y) (dom : Domain h c) :
    ¬ KeepsExit h c m (result x y % 256) ↔ ∃ k ∈ catalog, Witness h old c m k :=
  loss (normal_of_success a) dom

theorem unique_any (a : Keeps h old previous x y) (dom : Domain h c)
    (wk : Witness h old c m k) (wl : Witness h old c m l) : k = l :=
  unique (normal_of_success a) dom wk wl

theorem Witness.word (a : Keeps h old previous x y) (dom : Domain h c)
    (w : Witness h old c m k) : PageContract.Witness h old c m k.word := by
  obtain ⟨_,b⟩ := dom.total m
  have oldRun := normal_of_success a
  exact (PageContract.witness_iff oldRun b).mpr ((witness_iff oldRun b).mp w).word

theorem word_implies_exit (b : Keeps h c m x y) :
    KeepsExit h c m (result x y % 256) := ⟨x,y,b⟩

/-- Exactly which losses of a full return value are hidden by the exit byte? -/
theorem hidden_iff (a : Keeps h old previous x y) :
    KeepsExit h c m (result x y % 256) ∧ ¬ Keeps h c m x y ↔
      ∃ z, Keeps h c m z y ∧ x ≠ z ∧ x % 16 = z % 16 := by
  rw [keeps_iff a]
  constructor
  · rintro ⟨⟨z,b,eq⟩,lost⟩
    exact ⟨z,b,fun same => lost (same.symm ▸ b),eq⟩
  · rintro ⟨z,b,ne,eq⟩
    refine ⟨⟨z,b,eq⟩,fun kept => ?_⟩
    have same := Seen.unique kept b
    cases same
    exact ne rfl

end AbiLean.PageExit
