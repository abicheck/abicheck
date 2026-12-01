-- In the x86-64 fixture { char tag; int value; }, int has alignment 4.
-- Pack caps field alignment. After one byte the first aligned offset equals
-- that capped alignment. Caps above four therefore preserve this layout.
def fieldOffset (cap : Nat) : Nat := min cap 4

example (cap : Nat) (h : 4 ≤ cap) : fieldOffset cap = 4 :=
  Nat.min_eq_right h

def main : IO Unit := do
  for old in [1, 2, 4, 8] do
    for next in [1, 2, 4, 8] do
      let a := fieldOffset old
      let b := fieldOffset next
      IO.println s!"{old},{next},{a},{b},{if a == b then "compatible" else "breaking"}"
