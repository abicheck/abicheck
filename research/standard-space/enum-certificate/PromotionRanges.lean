import Std

namespace PromotionRanges

-- Encoding of the first four C++17 [conv.prom]/3 candidates on LP64.
-- Bounds describe the enum value range, not an arbitrary list of enumerators.
inductive Kind where
  | sint | uint | slong | ulong
  deriving DecidableEq

def selectKind (lo hi : Int) : Kind :=
  if -2147483648 ≤ lo ∧ hi ≤ 2147483647 then .sint
  else if 0 ≤ lo ∧ hi ≤ 4294967295 then .uint
  else if -9223372036854775808 ≤ lo ∧ hi ≤ 9223372036854775807 then .slong
  else .ulong

def fits (k : Kind) (lo hi : Int) : Prop :=
  match k with
  | .sint => -2147483648 ≤ lo ∧ hi ≤ 2147483647
  | .uint => 0 ≤ lo ∧ hi ≤ 4294967295
  | .slong => -9223372036854775808 ≤ lo ∧ hi ≤ 9223372036854775807
  | .ulong => 0 ≤ lo ∧ hi ≤ 18446744073709551615

def rank : Kind → Nat
  | .sint => 0
  | .uint => 1
  | .slong => 2
  | .ulong => 3

theorem firstFit (lo hi : Int)
    (supported : fits .slong lo hi ∨ fits .ulong lo hi) :
    fits (selectKind lo hi) lo hi ∧
    ∀ k, rank k < rank (selectKind lo hi) → ¬ fits k lo hi := by
  constructor
  · unfold selectKind
    split <;> try split <;> try split
    all_goals simp_all [fits] <;> omega
  · intro k
    cases k <;> unfold selectKind <;> split <;> try split <;> try split
    all_goals simp_all [rank, fits] <;> omega

end PromotionRanges
