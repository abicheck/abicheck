import Lean
import AbiLean.ArrayMemberPointerReferenceQualifiers
import AbiLean.ScalarMemberPointerReferenceQualifiers
import AbiLean.UnknownArrayMemberPointerReference
import AbiLean.ArrayMemberPointerValueQualifiers
import AbiLean.ScalarMemberPointerValueQualifiers
import AbiLean.PointerValuedMemberFields

open Lean
open AbiLean.MemberPointerQualifierAliases

def observationJson (obs : Observation) : Json :=
  Json.arr #[toJson obs.before, toJson obs.after, toJson obs.verdict, toJson obs.findings,
    toJson obs.typedClientAccepts, toJson obs.directClientAccepts, toJson obs.frozenClient]

def optionalBool (receipt : Json) (name : String) : Except String Bool :=
  match receipt.getObjVal? name with
  | .ok json => fromJson? json
  | .error _ => pure false

def pointerTransport (receipt : Json) :
    Except String (AbiLean.MemberMethodPointerQualifierAliases.Transport × Bool) := do
  let spelling ← match receipt.getObjVal? "indirection" with
    | .ok json => fromJson? (α := String) json
    | .error _ =>
      match receipt.getObjVal? "method_indirection" with
      | .ok json => fromJson? (α := String) json
      | .error _ => pure "*"
  match spelling with
  | "*" => pure (.pointer, false)
  | "&" => pure (.lvalue, false)
  | "&&" => pure (.rvalue, false)
  | "" => pure (.value, false)
  | "const &" => pure (.lvalue, true)
  | other => throw s!"unsupported member-pointer indirection {other}"

def verify (receipt : Json) : Except String Unit := do
  let standard ← receipt.getObjValAs? String "standard"
  unless standard ∈ ["c++17", "c++20", "c++23"] do
    throw s!"unsupported replay standard {standard}"
  let releases ← receipt.getObjValAs? Nat "compiled_releases"
  let comparisons ← receipt.getObjValAs? Nat "executed_scenarios"
  let arrayMember ← optionalBool receipt "array_member"
  let methodMember ← optionalBool receipt "method_member"
  let unknownBound ← optionalBool receipt "unknown_bound"
  let pointerField ← optionalBool receipt "pointer_field"
  let variesFieldDepth ← optionalBool receipt "varies_field_depth"
  let fieldQualification ← optionalBool receipt "field_qualification"
  let callbackField ← optionalBool receipt "callback_field"
  let namespacedCallbackField ← optionalBool receipt "namespaced_callback_field"
  let lookup ← match receipt.getObjVal? "callback_lookup" with
    | .ok json => fromJson? (α := String) json
    | .error _ => pure "qualified"
  let usesDirectCompact := lookup != "qualified"
  unless lookup ∈ ["qualified", "namespace-alias", "using-declaration", "chained-import",
      "using-directive", "directive-alias", "multiple-directives", "transitive-directive",
      "multiple-transitive-directives", "ranked-directives", "ranked-lexical",
      "ranked-transitive", "qualified-directive", "qualified-transitive",
      "qualified-shadow", "class-using-alias", "class-typedef",
      "nested-class-alias", "inherited-class-alias", "transitive-class-alias",
      "base-using-alias", "multiple-class-bases", "nonvirtual-class-diamond",
      "virtual-class-diamond", "virtual-base-dominance",
      "indirect-virtual-base-dominance", "contained-virtual-base-dominance",
      "aliased-class-base", "chained-class-base-alias", "aliased-virtual-dominance",
      "class-alias-qualifier", "chained-class-alias-qualifier",
      "inherited-class-alias-qualifier", "alias-template-qualifier",
      "chained-alias-template-qualifier", "specialized-alias-template-qualifier",
      "class-specialization-qualifier", "forward-specialization-qualifier",
      "aliased-specialization-qualifier", "inherited-specialization-member",
      "imported-specialization-member", "virtual-specialization-member",
      "import-from-template-base", "import-from-explicit-base",
      "inherit-from-aliased-template-base"] do
    throw s!"unsupported callback lookup {lookup}"
  if usesDirectCompact then
    unless namespacedCallbackField do
      throw "custom callback lookup requires a namespaced callback scope"
    unless (← receipt.getObjValAs? Nat "compact_spelling") == 2 do
      throw "custom callback lookup requires directly written compact rows"
  let (transport, constLvalue) ← pointerTransport receipt
  if (variesFieldDepth || fieldQualification || callbackField) && !pointerField then
    throw "field variation requires a pointer-valued data-member replay"
  if [variesFieldDepth, fieldQualification, callbackField].count true > 1 then
    throw "expected a single pointer-valued data-member variation"
  if namespacedCallbackField && !callbackField then
    throw "namespaced callback scope requires a callback field replay"
  if constLvalue && !fieldQualification then
    throw "const lvalue-reference transport requires a field qualification replay"
  if pointerField && (arrayMember || methodMember || unknownBound ||
      (transport.spelling != "" && transport.spelling != "&")) then
    throw "pointer-valued data-member replay requires value or lvalue-reference transport"
  if arrayMember && methodMember then
    throw "expected a single member shape"
  if unknownBound && (!arrayMember || transport.spelling == "*") then
    throw "unknown-bound replay requires an array-member pointer passed by reference or value"
  if transport.spelling == "" && !unknownBound && (arrayMember || methodMember) then
    throw "by-value replay requires a scalar member or known and unknown array bounds"
  let compiler ← if unknownBound then
    match ← receipt.getObjValAs? String "compiler_family" with
    | "gcc" => pure AbiLean.UnknownArrayMemberPointerReference.Compiler.gcc
    | "clang" => pure AbiLean.UnknownArrayMemberPointerReference.Compiler.clang
    | other => throw s!"unsupported compiler family {other}"
  else
    pure AbiLean.UnknownArrayMemberPointerReference.Compiler.clang
  let (counts, observations) :=
    if methodMember || transport.spelling != "*" then
      let reference := AbiLean.MemberMethodPointerQualifierAliases.reference
      let compact := if usesDirectCompact then AbiLean.PointerValuedMemberFields.directCompact
        else AbiLean.MemberMethodPointerQualifierAliases.compact
      let observe := if pointerField then
        let variation := if fieldQualification then
          AbiLean.PointerValuedMemberFields.Variation.qualification
        else if variesFieldDepth then .depth
        else if namespacedCallbackField then .namespacedCallback
        else if callbackField then .callback
        else .owner
        fun transport => AbiLean.PointerValuedMemberFields.observe variation transport constLvalue
      else if methodMember then
        AbiLean.MemberMethodPointerQualifierAliases.observe
      else if unknownBound then
        if transport.spelling == "" then
          fun _ => AbiLean.ArrayMemberPointerValueQualifiers.observe compiler (standard != "c++17")
        else
          AbiLean.UnknownArrayMemberPointerReference.observe compiler (standard != "c++17")
      else if transport.spelling == "" then
        fun _ => AbiLean.ScalarMemberPointerValueQualifiers.observe
      else if arrayMember then
        AbiLean.ArrayMemberPointerReferenceQualifiers.observe
      else
        AbiLean.ScalarMemberPointerReferenceQualifiers.observe
      ([(12, reference.length), (4, compact.length)],
        compact.map (observe transport))
    else
      ([(6, reference.length), (2, compact.length)], compact.map (observe arrayMember))
  unless (releases, comparisons) ∈ counts do
    throw "unexpected release or comparison count"
  let rows ← receipt.getObjVal? "compact_rows"
  unless rows == Json.arr ((observations.map observationJson).toArray) do
    throw "qualifier replay differs from the Lean observation"

def main (paths : List String) : IO Unit := do
  if paths.isEmpty then
    throw (IO.userError "provide at least one AbiForge qualifier replay receipt")
  for path in paths do
    let contents ← IO.FS.readFile path
    match Json.parse contents >>= verify with
    | .ok _ => IO.println s!"{path}: observation matches"
    | .error message => throw (IO.userError s!"{path}: {message}")
