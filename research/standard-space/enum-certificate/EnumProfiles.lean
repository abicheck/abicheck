import Std

namespace EnumProfiles

-- Bits select limit 256, short enums, packing and optimization respectively.
abbrev Profile := Fin 16
def bit (p : Profile) (k : Nat) := p.val / 2^k % 2 == 1

def width (p : Profile) : Nat :=
  if bit p 1 then (if bit p 0 then 2 else 1) else 4

def off (p : Profile) : Nat := if bit p 2 then 1 else width p

def facts (p : Profile) := (width p, off p, off p, off p + width p)

-- One representative per distinct layout, discarding optimization and
-- discarding packing precisely when it cannot change layout.
def key (p : Profile) : Fin 5 :=
  if bit p 1 then
    if bit p 0 then (if bit p 2 then 2 else 1) else 0
  else if bit p 2 then 4 else 3

theorem exactPartition : ∀ p q : Profile, key p = key q ↔ facts p = facts q := by decide
def representative (k : Fin 5) : Profile :=
  [2, 3, 7, 0, 4][k.val]!

theorem allClasses : ∀ k : Fin 5, key (representative k) = k := by decide

theorem exactTransitions (a b c d : Profile) :
    (key a, key b) = (key c, key d) ↔ (facts a, facts b) = (facts c, facts d) := by
  simp only [Prod.mk.injEq, exactPartition]

-- Bounded wire observation: producer writes value 17 at its enum offset
-- into eight zeroed bytes; consumer decodes its own little-endian slice.
def readValue (c p : Profile) : Nat :=
  if off c ≤ off p ∧ off p < off c + width c then 17 * 256^(off p - off c) else 0

theorem correctRead : ∀ c p : Profile, readValue c p = 17 ↔ off c = off p := by decide

def mask (a b : Profile) :=
  (decide (width a ≠ width b), decide (off a ≠ off b),
   decide (off a ≠ off b), decide (off a + width a ≠ off b + width b))

theorem maskRange : ∀ a b : Profile, mask a b ∈
    [(false,false,false,false), (false,true,true,true),
     (true,false,false,true), (true,true,true,true)] := by decide

theorem maskWitnesses :
    [mask 0 0, mask 0 4, mask 4 2, mask 0 2] =
    [(false,false,false,false), (false,true,true,true),
     (true,false,false,true), (true,true,true,true)] := by decide

theorem possibleReads : ∀ c p : Profile, readValue c p ∈ [0,17,4352,285212672] := by decide

end EnumProfiles
