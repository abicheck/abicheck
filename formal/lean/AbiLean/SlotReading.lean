import AbiLean.ScalarSlot

/-! The integer slot rule behind pointers, in arrays and through callbacks.

A type is a shape of derivations with a signedness at each scalar. Two
declarations with one shape share the stored data: the bits, the pointer that
is null or leads to more data, the elements, and the values that a call
exchanges. The model starts after transport, as in `ScalarSlot`.
-/

namespace AbiLean.SlotReading

open AbiLean.ScalarSlot

/-- What both declarations have in common. `pair` joins two slots: the
arguments and the result of a callback, or two members. -/
inductive Shape where
  | int (width : Nat)
  | ptr (pointee : Shape)
  | arr (bound : Nat) (element : Shape)
  | pair (first second : Shape)

/-- The signedness that one header declares at each scalar. -/
def Signs : Shape → Type
  | .int _ => Bool
  | .ptr s | .arr _ s => Signs s
  | .pair s t => Signs s × Signs t

/-- The data that both sides share. -/
def Data : Shape → Type
  | .int n => BitVec n
  | .ptr s => Option (Data s)
  | .arr k s => Fin k → Data s
  | .pair s t => Data s × Data t

/-- What a reader makes of the data. -/
def Meaning : Shape → Type
  | .int _ => Int
  | .ptr s => Option (Meaning s)
  | .arr k s => Fin k → Meaning s
  | .pair s t => Meaning s × Meaning t

def readAs : (s : Shape) → Signs s → Data s → Meaning s
  | .int _, sign, bits => read sign bits
  | .ptr s, signs, target => target.map (readAs s signs)
  | .arr _ s, signs, elements => fun i => readAs s signs (elements i)
  | .pair s t, signs, values => (readAs s signs.1 values.1, readAs t signs.2 values.2)

/-- Every scalar has a bit and every array has an element. -/
def Inhabited : Shape → Prop
  | .int n => 0 < n
  | .ptr s => Inhabited s
  | .arr k s => 0 < k ∧ Inhabited s
  | .pair s t => Inhabited s ∧ Inhabited t

/-- -1 at every scalar, behind pointers that are not null. -/
def probeOf : (s : Shape) → Data s
  | .int n => probe n
  | .ptr s => some (probeOf s)
  | .arr _ s => fun _ => probeOf s
  | .pair s t => (probeOf s, probeOf t)

/-- One stored value finds every sign change at every depth. -/
theorem probe_iff : (s : Shape) → Inhabited s → (old new : Signs s) →
    (readAs s old (probeOf s) = readAs s new (probeOf s) ↔ old = new)
  | .int _, pos, old, new => ScalarSlot.probe_iff pos old new
  | .ptr s, pos, old, new => by
    constructor
    · intro same
      exact (probe_iff s pos old new).mp (Option.some.inj same)
    · rintro rfl; rfl
  | .arr k s, pos, old, new => by
    constructor
    · intro same
      exact (probe_iff s pos.2 old new).mp (congrFun same ⟨0, pos.1⟩)
    · rintro rfl; rfl
  | .pair s t, pos, old, new => by
    constructor
    · intro same
      have parts := Prod.mk.inj same
      exact Prod.ext ((probe_iff s pos.1 _ _).mp parts.1) ((probe_iff t pos.2 _ _).mp parts.2)
    · rintro rfl; rfl

/-- Old and new agree on all shared data exactly when every scalar keeps its
signedness. Neither the depth nor the kind of derivation matters. -/
theorem compatible_iff (s : Shape) (pos : Inhabited s) (old new : Signs s) :
    (∀ data : Data s, readAs s old data = readAs s new data) ↔ old = new :=
  ⟨fun same => (probe_iff s pos old new).mp (same _), fun h _ => by rw [h]⟩

end AbiLean.SlotReading
