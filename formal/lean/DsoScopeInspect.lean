/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScope

/-! Replay one closed search. The first `--` terminates Lean's own option
processing. Inputs after CLIENT and before the second `--` are existing
directory entries in probe order. Those after it are earlier global objects
in binding order. Empty directories contribute no entry. -/
open AbiLean
open DsoLoad (Bytes)

private structure InputFile where
  path : String
  name : Bytes
  raw : Bytes

private def readInput (path : String) : IO InputFile := do
  let some name := (System.FilePath.mk path).fileName
    | throw (IO.userError s!"{path} has no basename")
  return ⟨path, name.toUTF8.data.toList, (← IO.FS.readBinFile path).data.toList⟩

/-- Attribute the returned bytes to their first eligible occurrence.
Only the first matching filename can enter the binding scope from search. -/
private def providerPath (client winner : Bytes) (entries earlier : List InputFile) :
    Option String := do
  if let some file := earlier.find? (fun f => f.raw == winner) then
    return file.path
  let (_, need) ← DsoProjection.request client
  let file ← entries.find? (fun f => f.name == need.library)
  guard (file.raw == winner)
  return file.path

private def report (client : Bytes) (entries earlier : List InputFile) : Option String := do
  let scope : DsoScope.Scope :=
    ⟨entries.map (fun f => (f.name, f.raw)), earlier.map InputFile.raw⟩
  match ← DsoScope.inspect client scope with
  | .absent => return "absent"
  | .version => return "version"
  | .symbol => return "symbol"
  | .returned winner _ obs =>
    let path ← providerPath client winner entries earlier
    return s!"returned {obs.leaf.value} {obs.leaf.value % 256} {path}"

private def usage : IO UInt32 := do
  IO.eprintln "usage: lake env lean --run DsoScopeInspect.lean -- CLIENT [ENTRY ...] -- [EARLIER ...]"
  return 2

def main (args : List String) : IO UInt32 := do
  let path :: rest := args | return ← usage
  let (entries, "--" :: earlier) := rest.span (· != "--") | return ← usage
  if path == "--" || earlier.contains "--" then return ← usage
  try
    let client := (← IO.FS.readBinFile path).data.toList
    let result := report client (← entries.mapM readInput) (← earlier.mapM readInput)
    IO.println (result.getD "unsupported")
    return if result.isSome then 0 else 1
  catch e =>
    IO.eprintln e
    return 2
