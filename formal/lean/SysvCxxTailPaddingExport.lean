import AbiLean.SysvCxxTailPadding

open AbiLean.SysvCxxTailPadding

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," ([caseName p, toString (breaks p),
      toString geometry.1, toString geometry.2] ++
      (sample schedule p).map toString))
