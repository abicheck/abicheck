/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverFormat

/-! The descriptor annotation on the close line determines its numeric key. -/
namespace AbiLean.OriginTag

def tag (key : Nat) := "</memfd:abicheck-" ++ toString key ++ ">(deleted)"

def close (key : Nat) := "close(3" ++ tag key ++ ") = 0"

private def addDigit (n : Nat) (c : Char) := n*10 + (c.toNat - '0'.toNat)

private theorem digit : ∀ i : Fin 10, i.val.digitChar.toNat - '0'.toNat = i.val :=
  by decide +kernel

private theorem digits (fuel n : Nat) (more : n < fuel) (acc : List Char) :
    (Nat.toDigitsCore 10 fuel n acc).foldl addDigit 0 = acc.foldl addDigit n := by
  induction fuel generalizing n acc with
  | zero => omega
  | succ fuel ih =>
    have decode (k : Nat) : addDigit k (n%10).digitChar = k*10 + n%10 := by
      unfold addDigit
      rw [digit ⟨n%10,by omega⟩]
    rw [Nat.toDigitsCore]
    split
    · rw [List.foldl_cons,decode,show 0*10 + n%10 = n by omega]
    · rw [ih _ (by omega),List.foldl_cons,decode,show n/10*10 + n%10 = n by omega]

theorem injective {a b : Nat} (eq : close a = close b) : a = b := by
  have chars := congrArg String.data eq
  have same : Nat.toDigits 10 a = Nat.toDigits 10 b :=
    List.append_cancel_left (List.append_cancel_right
      (List.append_cancel_left (List.append_cancel_right chars)))
  have value (n : Nat) : (Nat.toDigits 10 n).foldl addDigit 0 = n :=
    digits (n+1) n (by omega) []
  rw [← value a,same,value]

end AbiLean.OriginTag
