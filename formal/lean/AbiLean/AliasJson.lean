/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasEvents
import Lean.Data.Json

/-! Shared field names for the one- and two-provider inspectors. -/
namespace AbiLean.AliasJson
open AliasModel
open Lean (Json toJson)

private def fault (reader : String) (pc addr index : Nat) (why : PageRead.Denial)
    (fields : List (String × Json)) : Json :=
  let reason := match why with
    | .unmapped => "unmapped"
    | .protectedPage => "protected"
  Json.mkObj ([("status",.str "fault"),("reader",.str reader),("pc",toJson pc),
    ("offset",toJson addr),("index",toJson index),("reason",.str reason)] ++ fields)

def describe : Event → Json
  | .dependency => Json.mkObj [("status",.str "dependency")]
  | .version => Json.mkObj [("status",.str "version")]
  | .missingPeer => Json.mkObj [("status",.str "missingPeer")]
  | .missingSlot => Json.mkObj [("status",.str "missingSlot")]
  | .returned x y code =>
    Json.mkObj [("status",.str "returned"),("values",toJson [x,y]),("exit",toJson code)]
  | .first pc addr index why => fault "a" pc addr index why []
  | .second x pc addr index why => fault "b" pc addr index why [("first",toJson x)]

def label (m : PageModel.Mode) : String :=
    let slot := match m.slot with
      | none => ""
      | some .protectedPage => "protectSlot"
      | some .unmapped => "unmapSlot"
    let last := match m.data with
      | none => ""
      | some .protectedPage => "protectData"
      | some .unmapped => "unmapData"
    if slot.isEmpty then (if last.isEmpty then "open" else last)
    else if last.isEmpty then slot else slot ++ "+" ++ last

end AbiLean.AliasJson
