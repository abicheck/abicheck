import AbiLean.EmbedResources

open AbiLean.EmbedResources

private def renderBytes (values : List Nat) : String :=
  let digits := "0123456789abcdef".toList.toArray
  String.mk (values.flatMap fun byte => [digits[byte / 16]!, digits[byte % 16]!])

def main : IO Unit := do
  for row in canonical do
    let (before, after) := observe row
    IO.println s!"{row.1.1.val},{row.2.1.val},{renderBytes before},{renderBytes after}"
