/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.NeededFiles
import Lean.Data.Json

/-! Replay GNU ld graph inputs. The order is the full FIFO name closure,
including missing names as leaves. Patches describe complete plans only. -/
open AbiLean NeededFiles
open Lean (Json toJson)

private def text (s : DsoLoad.Bytes) : Option Json :=
  (String.fromUTF8? ⟨s.toArray⟩).map Json.str

private def patch (p : NeededBinding.Patch) : Option Json := do
  return .arr #[← text p.request.key.name,← text p.target.owner,
    toJson p.request.got,toJson p.target.sym.value]

private def describe (values : Bool) (i : Input) : Option Json := do
  let names := NeededGraph.order (NeededLink.graph i.catalog) i.client.needed
  let order ← names.mapM text
  let makeReport := fun (status : String) (patches : Array Json) (exit : Json) (extra : List (String × Json)) =>
      Json.mkObj ([("order",.arr order.toArray),("status",.str status),
        ("patches",.arr patches),("exit",exit)] ++ extra)
  match ← evaluate i with
  | .dependency _ => return makeReport "dependency" #[] .null []
  | .version _ => return makeReport "version" #[] .null []
  | .symbol _ => return makeReport "symbol" #[] .null []
  | .returned a b o =>
    let extra := if values then [("values",toJson [o.first,o.second])] else []
    return makeReport "returned" #[← patch a,← patch b] (toJson o.status) extra

private def readFile (path : String) : IO File := do
  let some name := (System.FilePath.mk path).fileName
    | throw (IO.userError s!"expected a file path, received {path}")
  return (name.toUTF8.data.toList,(← IO.FS.readBinFile path).data)

def main (args : List String) : IO UInt32 := do
  let (values, args) := match args with
    | "--values" :: rest => (true,rest)
    | _ => (false,args)
  let path :: rest := args
    | IO.eprintln "usage: lake env lean --run NeededInspect.lean -- [--values] CLIENT [DSO ...]"
      return 2
  try
    let bytes := (← IO.FS.readBinFile path).data
    let files ← rest.mapM readFile
    let some report := (unpack bytes files).bind (describe values)
      | IO.eprintln "unsupported ELF, call shape or non-UTF-8 name"
        return (1 : UInt32)
    IO.println report.compress
    return 0
  catch e =>
    IO.eprintln e
    return 2
