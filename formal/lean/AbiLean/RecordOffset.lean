/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderRaw

/-!
# Word indices and initialized records

The supported fields are nonempty structures recursively made of int.
Each leaf has size and alignment four. Consecutive members therefore
start on four-byte boundaries without interior or tail padding.
-/
namespace AbiLean.RecordOffset
open SourceProjection (Env Value lookup follow Binds)

mutual
  def words (v : Value) : List Int :=
    match v with
    | .integer n => [n]
    | .record e => fields e
  termination_by structural v

  def fields (e : Env) : List Int :=
    match e with
    | [] => []
    | (_,v) :: vs => words v ++ fields vs
  termination_by structural e
end

def locate (e : Env) (x : String) : Option (Nat × Value) :=
  match e with
  | [] => none
  | (name,v) :: rest =>
    if name = x then some (0,v)
    else (locate rest x).map fun p => ((words v).length + p.1,p.2)

def index (v : Value) : List String → Option Nat
  | [] => match v with
    | .integer _ => some 0
    | .record _ => none
  | f :: fs => match v with
    | .integer _ => none
    | .record e => do
      let p ← locate e f
      let k ← index p.2 fs
      return p.1 + k

end AbiLean.RecordOffset
