import AbiLean.SysvCxxVectorTargetReturn

open AbiLean.SysvCxxVectorTargetReturn

def main : IO Unit :=
  transitions.forM fun p =>
    IO.println (String.intercalate "," ([caseName p, caseName (representative p),
      (carriers p).1.label, (carriers p).2.label] ++
      (arguments p).flatMap (fun (a, b) => [argumentLabel a, argumentLabel b]) ++
      (toString (changed p) :: (native p).map toString)))
