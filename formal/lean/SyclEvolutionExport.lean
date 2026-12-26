import AbiLean.SyclEvolution

open AbiLean.SyclEvolution

def main : IO Unit := do
  for (shape, edit, old, new) in cells do
    IO.println s!"impact,{shape.text},{edit},{(impact shape old new).text}"
    for form in forms shape old new do
      let before := ((built shape old new form).map Built.text).getD "-"
      let after := ((rebuilt shape old new form).map Rebuilt.text).getD "-"
      IO.println s!"client,{shape.text},{edit},{form.text},{before},{after}"
