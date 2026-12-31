/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SysvProjection
import AbiLean.FieldOffset

/-!
# A checked projection for one SysV LP64 leaf function

The initial RDI points at the beginning of a stable readable byte array.
The caller observes the unsigned value returned in EAX. The stack and
return address are valid. No signals, faults, races or address wraparound.
The instruction semantics below specifies only two MOV encodings followed
by RET. This is a specification of a fragment, not an x86 correctness claim.
-/
namespace AbiLean.SysvAccessProjection
open SysvProjection SysvBoundary

abbrev Bytes := List UInt8

/-- MOV EAX,[RDI] and MOV EAX,[RDI+disp8] with a nonnegative displacement. -/
inductive Encoding : Bytes → Nat → Prop where
  | base : Encoding [0x8b, 0x07, 0xc3] 0
  | disp (d : UInt8) (valid : d.toNat < 128) : Encoding [0x8b, 0x47, d, 0xc3] d.toNat

def decode : Bytes → Option Nat
  | [op, mode, ret] =>
    if op = 0x8b ∧ mode = 7 ∧ ret = 0xc3 then some 0 else none
  | [op, mode, d, ret] =>
    if op = 0x8b ∧ mode = 0x47 ∧ ret = 0xc3 ∧ d.toNat < 128 then some d.toNat else none
  | _ => none

theorem decode_iff (code : Bytes) (d : Nat) : decode code = some d ↔ Encoding code d := by
  constructor
  · intro h
    unfold decode at h
    split at h
    · split at h
      · rename_i good
        obtain ⟨rfl,rfl,rfl⟩ := good
        cases h
        exact .base
      · contradiction
    · split at h
      · rename_i good
        obtain ⟨rfl,rfl,rfl,hpos⟩ := good
        cases h
        exact .disp _ hpos
      · contradiction
    · contradiction
  · intro enc
    cases enc with
    | base => rfl
    | disp byte ok => simp [decode, ok]

def load32 (mem : Bytes) (offset : Nat) : Option Nat :=
  match mem.drop offset with
  | a :: b :: c :: d :: _ =>
    some (a.toNat + 256 * (b.toNat + 256 * (c.toNat + 256 * d.toNat)))
  | _ => none

/-- A failed check is outside the certificate, never evidence of safety. -/
def checkRead (code mem : Bytes) (offset expected : Nat) : Bool :=
  decide (decode code = some offset ∧ load32 mem offset = some expected)

theorem checked (code mem : Bytes) (offset expected : Nat) :
    checkRead code mem offset expected = true ↔
    Encoding code offset ∧ load32 mem offset = some expected := by
  simp [checkRead, decode_iff]

inductive State where
  | entry (code mem : Bytes)
  | fetch (offset : Nat) (mem : Bytes)
  | returned (eax : Nat)

inductive Step : State → State → Prop where
  | issue : Encoding code offset → Step (.entry code mem) (.fetch offset mem)
  | access : load32 mem offset = some v → Step (.fetch offset mem) (.returned v)

def leaf : Machine State Nat := ⟨Step, fun s r => s = .returned r⟩

def view : View State Nat Nat
  | (.fetch off _, .returned v) => some (⟨.representation,off⟩,v)
  | _ => none

def client (offset : Nat) : SysvBoundary.Consumer Nat Nat Nat :=
  .next ⟨.representation, offset⟩ .done

/-- Total on arbitrary requests as required by Boundary. The relation below
guarantees a successful load at each reachable request. -/
def provider (mem : Bytes) : Boundary Nat Nat := fun _ q => (load32 mem q.input).getD 0

def Related (mem : Bytes) (s : State) (_ : List (Contact Nat Nat))
    (c : SysvBoundary.Consumer Nat Nat Nat) : Prop :=
  match s with
  | .entry code data => data = mem ∧ ∃ d v, Encoding code d ∧
      load32 mem d = some v ∧ c = client d
  | .fetch d data => data = mem ∧ (∃ v, load32 mem d = some v) ∧ c = client d
  | .returned v => c = .done v

def simulation (mem : Bytes) : Simulation leaf view (provider mem) where
  rel := Related mem
  finish := by
    intro s h c r rel stop
    change s = .returned r at stop
    cases stop
    exact rel
  silent := by
    intro s h c t rel step e
    cases step with
    | issue enc =>
      obtain ⟨same,d,v,enc',ok,eq⟩ := rel
      cases Option.some.inj (((decode_iff _ _).mpr enc').symm.trans ((decode_iff _ _).mpr enc))
      exact ⟨same, ⟨v,ok⟩, eq⟩
    | access => cases e
  visible := by
    intro s h c t q a rel step e
    cases step with
    | issue => cases e
    | access ok =>
      obtain ⟨rfl,_,rfl⟩ := rel
      cases e
      exact ⟨.done,rfl,by simp [provider,ok],rfl⟩

def progress (mem : Bytes) : Progress (simulation mem) where
  rank := fun s => match s with | .entry .. => 1 | _ => 0
  live := by
    intro s h c rel
    cases s with
    | entry =>
      obtain ⟨_,_,_,enc,_⟩ := rel
      exact .inr ⟨_, Step.issue enc⟩
    | fetch =>
      obtain ⟨rfl,⟨_,ok⟩,_⟩ := rel
      exact .inr ⟨_, Step.access ok⟩
    | returned v => exact .inl ⟨v,rfl⟩
  decreases := by
    intro s h c t _ step e
    cases step with
    | issue => exact Nat.zero_lt_one
    | access => cases e

def trace (code mem : Bytes) (d v : Nat) : Path State :=
  [(.entry code mem, .fetch d mem), (.fetch d mem, .returned v)]

theorem certified {code mem : Bytes} {d v : Nat} (ok : checkRead code mem d v = true) :
    (simulation mem).rel (.entry code mem) [] (client d) ∧
    Ends leaf (.entry code mem) (trace code mem d v) v ∧ Settles leaf (.entry code mem) := by
  obtain ⟨enc,read⟩ := (checked _ _ _ _).mp ok
  have rel : (simulation mem).rel (.entry code mem) [] (client d) :=
    ⟨rfl,d,v,enc,read,rfl⟩
  exact ⟨rel, .step (.issue enc) (.step (.access read) (.stop rfl)),
    settles _ (progress _) rel⟩

theorem execution_iff (code mem : Bytes) (path : Path State) (v : Nat) :
    Ends leaf (.entry code mem) path v ↔
      ∃ d, checkRead code mem d v = true ∧ path = trace code mem d v := by
  constructor
  · intro run
    cases run with
    | stop impossible => cases impossible
    | step issue tail =>
      cases issue with
      | issue enc =>
        cases tail with
        | stop impossible => cases impossible
        | step access last =>
          cases access with
          | access ok =>
            cases last with
            | step impossible => cases impossible
            | stop eq =>
              cases eq
              exact ⟨_, (checked _ _ _ _).mpr ⟨enc,ok⟩, rfl⟩
  · rintro ⟨_,ok,rfl⟩
    exact (certified ok).2.1

/-- For this grammar every observable difference between two completed
runs is captured by a test at one of 128 offsets. Both runs must be in
bounds. The bound comes from the encoding, not from the number of slots. -/
theorem finite_tests (old new : Bytes) :
    (∀ code d x y, checkRead code old d x = true → checkRead code new d y = true → x = y) ↔
    ∀ d ∈ List.range 128, ∀ x y, load32 old d = some x → load32 new d = some y → x = y := by
  constructor
  · intro all d member x y a b
    have lt := List.mem_range.mp member
    have eq : (UInt8.ofNat d).toNat = d := by
      change d % 256 = d
      exact Nat.mod_eq_of_lt (by omega)
    have enc := Encoding.disp (UInt8.ofNat d) (eq.symm ▸ lt)
    rw [eq] at enc
    exact all _ d x y ((checked _ _ _ _).mpr ⟨enc,a⟩) ((checked _ _ _ _).mpr ⟨enc,b⟩)
  · intro tests code d x y a b
    obtain ⟨enc,left⟩ := (checked _ _ _ _).mp a
    have lt : d < 128 := by cases enc with
    | base => decide
    | disp _ valid => exact valid
    exact tests d (List.mem_range.mpr lt) x y left ((checked _ _ _ _).mp b).2

/-- Same frozen code and a specified old value. A fresh build on the new
record restores this value. The input offsets are those of the checked
instructions. Interpreting them as a particular field requires the binding
of this function to that field. There is no claim about DWARF extraction. -/
theorem frozen_regression {frozen rebuilt old new : Bytes} {d d' expected observed : Nat}
    (before : checkRead frozen old d expected = true)
    (after : checkRead frozen new d observed = true)
    (fresh : checkRead rebuilt new d' expected = true)
    (broken : observed ≠ expected) :
    d ≠ d' ∧ (∀ field, fires ⟨field,some (8*d),some (8*d')⟩ = true) ∧
    ∃ pre q x y, Occurs view (trace frozen old d expected) pre q x ∧
      Occurs view (trace frozen new d observed) pre q y ∧ x ≠ y ∧
      q.slot = .representation ∧ q.slot.operation = .access ∧
      FirstMismatch (provider old) (provider new) [] 1 (client d) q.slot := by
  have diff : d ≠ d' := by
    rintro rfl
    exact broken (Option.some.inj (((checked _ _ _ _).mp after).2.symm.trans
      ((checked _ _ _ _).mp fresh).2))
  obtain ⟨init₁,run₁,_⟩ := certified before
  obtain ⟨init₂,run₂,_⟩ := certified after
  obtain ⟨pre,q,x,y,l,r,ne,_,_,first⟩ :=
    no_omission (simulation old) (simulation new) init₁ init₂ run₁ run₂
      (fun v => v = expected) rfl broken
  have exactSlot : q.slot = .representation := by
    have mismatch : FirstMismatch (provider old) (provider new) [] 1 (client d) q.slot := first
    generalize q.slot = slot at mismatch ⊢
    cases mismatch with
    | here => rfl
    | later _ rest => cases rest
  refine ⟨diff,?_,pre,q,x,y,l,r,ne,exactSlot,by rw [exactSlot]; rfl,first⟩
  intro field
  simp [fires]
  omega

/-- A lossy projection. The old displacement is known and only the size
of the provider's record is returned. -/
def sizeOnly : View State Nat Nat
  | (.fetch off mem, .returned _) => some (⟨.extent,off⟩,mem.length)
  | _ => none

theorem size_insufficient {frozen old new : Bytes} {d x y : Nat}
    (left : checkRead frozen old d x = true) (right : checkRead frozen new d y = true)
    (same : old.length = new.length) (different : x ≠ y)
    {b₁ b₂ : Boundary Nat Nat} (a : Simulation leaf sizeOnly b₁) (b : Simulation leaf sizeOnly b₂)
    (c : SysvBoundary.Consumer Nat Nat Nat)
    (s₁ : a.rel (.entry frozen old) [] c) (s₂ : b.rel (.entry frozen new) [] c) : False :=
  collision (certified left).2.1 (certified right).2.1
    (by simp [trace,sizeOnly,same]) different a b s₁ s₂

example : checkRead [0x8b,7,0xc3] [0x78,0x56,0x34,0x12] 0 0x12345678 = true := by decide
example : checkRead [0x8b,7,0xc3] [0,0,0] 0 0 = false := by decide
example : decode [0x8b,0x47,0x80,0xc3] = none := by decide
example : decode [0x8b,7] = none := by decide
example : decode [0x8b,7,0xc3,0] = none := by decide

end AbiLean.SysvAccessProjection
