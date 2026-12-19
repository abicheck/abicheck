import AbiLean.FamilyReduction

open AbiLean.FamilyReduction

def familyLabel : Family → String
  | .nested => "nested"
  | .template => "template"
  | .templateStatic => "template_static"

def main : IO Unit := do
  IO.println "family,count,width,representative,stride,offset,size"
  for x in full do
    let (_, _, s, off, sz) := key x
    IO.println s!"{familyLabel x.family},{x.count},{x.width},{(representative x).width},{s},{off},{sz}"
