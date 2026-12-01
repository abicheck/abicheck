-- Linux x86-64 GCC/Clang C enum representation for the ranges exercised here.
def shortWidth (lo hi : Int) : Nat :=
  if lo < 0 then
    if -128 ≤ lo && hi ≤ 127 then 1 else if -32768 ≤ lo && hi ≤ 32767 then 2 else 4
  else if hi ≤ 255 then 1 else if hi ≤ 65535 then 2 else 4

def main : IO Unit := do
  for (lo, hi) in [((0:Int),255),(0,256),(0,65536),(-128,127),(-129,127),(-32769,0)] do
    for reverse in [false,true] do
      let short := shortWidth lo hi
      let (a,b) := if reverse then (short,4) else (4,short)
      IO.println s!"enum,{lo},{hi},{reverse},{a},{b}"
  -- Each inner type occupies four bytes; its alignment determines its
  -- offset after a char in the enclosing record, even when sizeof is stable.
  for shape in ["union","bits"] do
    IO.println s!"{shape},0,0,false,4,{min 4 1}"
