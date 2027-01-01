/- SPDX-License-Identifier: Apache-2.0 -/
import Init

/-!
# Source bytes to preprocessing tokens for the direct-read fragment

Space and tab separate tokens. LF is kept to check directive boundaries.
Other than the fixed include line, the profile uses ASCII letters, digits
and a small punctuation alphabet. Adjacent alphanumerics form a single
token, even if the result will be rejected by the grammar.
-/
namespace AbiLean.HeaderLex

abbrev Bytes := List UInt8
abbrev Tokens := List String

def text (bs : Bytes) := String.mk (bs.map fun b => Char.ofNat b.toNat)

inductive Group where
  | word | space | special | outside
  deriving DecidableEq

def group (b : UInt8) : Group :=
  if 48 ≤ b && b ≤ 57 || 65 ≤ b && b ≤ 90 || 97 ≤ b && b ≤ 122 then .word
  else if b == 9 || b == 32 then .space
  else if [10,35,40,41,44,46,59,61,123,125].contains b then .special
  else .outside

def letter (b : UInt8) := group b == .word

/-- Maximal initial segment satisfying the character predicate. -/
inductive Segment {α : Type} (p : α → Bool) : List α → List α → List α → Prop
  | endAt : Segment p [] [] []
  | boundary {a xs} (h : p a = false) : Segment p (a :: xs) [] (a :: xs)
  | more {a xs ys zs} (h : p a = true) (t : Segment p xs ys zs) :
      Segment p (a :: xs) (a :: ys) zs

def cut {α : Type} (p : α → Bool) : List α → List α × List α
  | [] => ([],[])
  | b :: bs => if p b then let t := cut p bs; (b :: t.1,t.2) else ([],b :: bs)

theorem cut_ok {α : Type} (p : α → Bool) (xs : List α) :
    Segment p xs (cut p xs).1 (cut p xs).2 := by
  induction xs with
  | nil => exact .endAt
  | cons a xs ih =>
    cases h : p a
    · simpa [cut,h] using Segment.boundary (xs := xs) h
    · simpa [cut,h] using Segment.more h ih

theorem Segment.eq {α : Type} {p : α → Bool} {xs ys zs : List α} (h : Segment p xs ys zs) :
    cut p xs = (ys,zs) := by
  induction h with
  | endAt => rfl
  | boundary no => simp [cut,no]
  | more yes _ ih => simp [cut,yes,ih]

theorem Segment.join {α : Type} {p : α → Bool} {xs ys zs : List α} (h : Segment p xs ys zs) :
    xs = ys ++ zs := by
  induction h with
  | endAt | boundary => rfl
  | more _ _ ih => rw [List.cons_append,← ih]

theorem cut_le {α : Type} (p : α → Bool) (xs : List α) :
    (cut p xs).2.length ≤ xs.length := by
  have h := congrArg List.length (cut_ok p xs).join
  rw [List.length_append] at h
  omega

inductive Lexed : Bytes → Tokens → Prop
  | nil : Lexed [] []
  | space {b bs ts} (h : group b = .space) (tail : Lexed bs ts) : Lexed (b :: bs) ts
  | special {b bs ts} (h : group b = .special) (tail : Lexed bs ts) :
      Lexed (b :: bs) (text [b] :: ts)
  | word {b bs head rest ts} (h : group b = .word)
      (maximal : Segment letter bs head rest) (tail : Lexed rest ts) :
      Lexed (b :: bs) (text (b :: head) :: ts)

def scan : Nat → Bytes → Option Tokens
  | _, [] => some []
  | 0, _ :: _ => none
  | n+1, b :: bs =>
    match group b with
    | .space => scan n bs
    | .special => (scan n bs).map (text [b] :: ·)
    | .word =>
      let t := cut letter bs
      (scan n t.2).map (text (b :: t.1) :: ·)
    | .outside => none

def tokens (bs : Bytes) := scan bs.length bs

variable {bs : Bytes} {ts : Tokens} {n : Nat}

theorem sound (ok : scan n bs = some ts) : Lexed bs ts := by
  induction n generalizing bs ts with
  | zero =>
    cases bs with
    | nil => cases ok; exact .nil
    | cons => contradiction
  | succ n ih =>
    cases bs with
    | nil => cases ok; exact .nil
    | cons b bs =>
      cases h : group b <;> simp [scan,h] at ok
      · obtain ⟨_,tail,rfl⟩ := ok
        exact .word h (cut_ok letter bs) (ih tail)
      · exact .space h (ih ok)
      · obtain ⟨_,tail,rfl⟩ := ok
        exact .special h (ih tail)

theorem Lexed.complete (ok : Lexed bs ts) (enough : bs.length ≤ n) : scan n bs = some ts := by
  induction ok generalizing n with
  | nil => cases n <;> rfl
  | space h _ ih =>
    cases n with
    | zero => simp at enough
    | succ n => simp [scan,h,ih (by simpa using enough : _ ≤ n)]
  | special h _ ih =>
    cases n with
    | zero => simp at enough
    | succ n => simp [scan,h,ih (by simpa using enough : _ ≤ n)]
  | word h maximal _ ih =>
    cases n with
    | zero => simp at enough
    | succ n =>
      rw [maximal.join,List.length_cons,List.length_append] at enough
      simp [scan,h,maximal.eq,ih (by omega : _ ≤ n)]

theorem tokens_iff : tokens bs = some ts ↔ Lexed bs ts :=
  ⟨sound,fun h => h.complete (Nat.le_refl _)⟩

theorem Lexed.unique {us : Tokens} (a : Lexed bs ts) (b : Lexed bs us) : ts = us :=
  Option.some.inj (tokens_iff.mpr a |>.symm.trans (tokens_iff.mpr b))

end AbiLean.HeaderLex
