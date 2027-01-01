/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseCapture

/-!
# Binary format of the in-process observer

Each segment is preceded by four unsigned little-endian words.
The executable decoder must consume the entire byte stream, including
the value of the client debugger pointer and every object's load base.
-/
namespace AbiLean.PhaseWire
open PhaseCapture (Snapshot)
open LiveSpace (Site base)
open OwnerPlacement (Bases)
open DataMemory (encode encode_length encode_value)
open DsoLoad (Bytes littleEndian)

def code : Site → Nat
  | .app => 0
  | .left => 1
  | .right => 2
  | .owner => 3
  | .extra => 4

private def site : Nat → Site
  | 0 => .app
  | 1 => .left
  | 2 => .right
  | 3 => .owner
  | _ => .extra

def Valid (b : Bases) (r : Snapshot) :=
  base b r.site < 2^64 ∧ r.va < 2^64 ∧ 0 < r.bytes.length ∧ r.bytes.length ≤ 16384

instance (b r) : Decidable (Valid b r) := by unfold Valid; infer_instance

def block (b : Bases) (r : Snapshot) :=
  encode (code r.site) 8 ++ (encode (base b r.site) 8 ++
    (encode r.va 8 ++ (encode r.bytes.length 8 ++ r.bytes)))

def pack (b : Bases) (z : Nat) (rs : List Snapshot) :=
  encode z 8 ++ rs.flatMap (block b)

def Format (b : Bases) (z : Nat) (raw : Bytes) (rs : List Snapshot) :=
  z < 2^64 ∧ (∀ r ∈ rs, Valid b r) ∧ raw = pack b z rs

instance (b z raw rs) : Decidable (Format b z raw rs) := by unfold Format; infer_instance

private def word (raw : Bytes) := (littleEndian (raw.take 8),raw.drop 8)

/-- A candidate parser. Even a guessed record with an unknown role,
a truncated header or the wrong base must pass the full encoding test. -/
private def next (raw : Bytes) : Snapshot × Bytes :=
  let (tag,a) := word raw
  let (_,c) := word a
  let (va,d) := word c
  let (n,payload) := word d
  (⟨site tag,va,payload.take n⟩,payload.drop n)

private def guess : Nat → Bytes → List Snapshot
  | 0,_ => []
  | _+1,[] => []
  | fuel+1,h :: t =>
    let (row,tail) := next (h :: t)
    row :: guess fuel tail

def decode (b : Bases) (z : Nat) (raw : Bytes) : Option (List Snapshot) :=
  let body := raw.drop 8
  let rs := guess body.length body
  if Format b z raw rs then some rs else none

variable {raw : Bytes} {r : Snapshot} {rs : List Snapshot} {b : Bases} {z n : Nat}

private theorem take_word (fit : n < 2^64) (tail : Bytes) :
    word (encode n 8 ++ tail) = (n,tail) := by
  have eq := encode_length n 8
  have a : (encode n 8 ++ tail).take 8 = encode n 8 :=
    eq ▸ List.take_left (l₁ := encode n 8) (l₂ := tail)
  have c : (encode n 8 ++ tail).drop 8 = tail :=
    eq ▸ List.drop_left (l₁ := encode n 8) (l₂ := tail)
  exact Prod.ext (a ▸ encode_value (n := 8) fit) c

private theorem next_eq (ok : Valid b r) (tail : Bytes) :
    next (block b r ++ tail) = (r,tail) := by
  have ht : code r.site < 2^64 := by cases r.site <;> decide
  have hn : r.bytes.length < 2^64 := by have := ok.2.2.2; omega
  have found : site (code r.site) = r.site := by cases r.site <;> rfl
  simp only [block,List.append_assoc,next,take_word ht,take_word ok.1,take_word ok.2.1,
    take_word hn,found,List.take_left,List.drop_left]

private theorem guess_eq (ok : ∀ r ∈ rs, Valid b r)
    (fuel : Nat) (enough : (rs.flatMap (block b)).length ≤ fuel) :
    guess fuel (rs.flatMap (block b)) = rs := by
  induction rs generalizing fuel with
  | nil => cases fuel <;> rfl
  | cons r rs ih =>
    rw [List.flatMap_cons,List.length_append] at enough
    have positive : 0 < (block b r).length := by simp [block,encode_length]; omega
    cases fuel with
    | zero => omega
    | succ k =>
      have recEq := ih (fun _ h => ok _ (List.mem_cons_of_mem _ h)) k (by omega)
      rw [List.flatMap_cons]
      generalize eq : block b r ++ rs.flatMap (block b) = data
      have step := next_eq (ok r (by simp)) (rs.flatMap (block b))
      rw [eq] at step
      cases data with
      | nil =>
        have le := congrArg List.length eq
        rw [List.length_append,List.length_nil] at le
        omega
      | cons h t => rw [guess,step]; exact congrArg (List.cons r) recEq

theorem decode_iff : decode b z raw = some rs ↔ Format b z raw rs := by
  constructor
  · unfold decode
    dsimp only
    split
    · intro eq; cases eq; assumption
    · intro eq; contradiction
  · rintro ok
    have eq := ok.2.2
    have rest : raw.drop 8 = rs.flatMap (block b) := by
      rw [eq,pack]
      have hit := take_word ok.1 (rs.flatMap (block b))
      exact congrArg Prod.snd hit
    unfold decode
    dsimp only
    rw [rest,guess_eq ok.2.1 _ (Nat.le_refl _),if_pos ok]

theorem unique (a : Format b z raw rs) {other} (c : Format b z raw other) :
    rs = other :=
  Option.some.inj ((decode_iff.mpr a).symm.trans (decode_iff.mpr c))

end AbiLean.PhaseWire
