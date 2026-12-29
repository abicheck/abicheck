import AbiLean.SysvCxxVector512

open AbiLean.SysvCxxVector512

def main : IO Unit :=
  transitions.forM fun p =>
    IO.println (String.intercalate "," ([caseName p, caseName (representative p)] ++
      (carriers p).1.labels ++ (carriers p).2.labels ++
      (toString (changed p) :: (native p).map toString)))
