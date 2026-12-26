import AbiLean.ApiBasis.LanguageModel

/-!
# Newer language constructs and header files: the rows

The declarations `abiforge/model/api_basis/language.py` and `header_files.py`
compile. Each row is computed from them by the rules in `LanguageModel`.
-/
namespace AbiLean.ApiBasis.Language

private def fns (fs : List Fn) : Header := { functions := fs.map (·, none) }

/-! ## How a function may be evaluated, and what it is -/

private def area : Fn := { name := "la_area", body := .times 3 }
private def flag : Fn := { name := "la_flag", body := .times 4, mode := .immediate }
private def clamp : Fn := { name := "la_clamp", body := .capped 9 }
private def ratio : Fn := { name := "la_ratio", body := .half }
private def legacy : Fn := { name := "la_legacy", body := .plus 4 }

private def functionEdits : List LangEdit := [
  { cls := "inline_function/consteval_added", edit := "function_became_consteval"
    old := fns [area], new := fns [{ area with mode := .immediate }]
    uses := [.call "la_area" 3 false] },
  { cls := "inline_function/consteval_removed", edit := "function_lost_consteval"
    old := fns [flag], new := fns [{ flag with mode := .anytime }]
    uses := [.call "la_flag" 2 true] },
  { cls := "inline_function/became_function_object", edit := "function_became_object"
    old := fns [clamp], new := fns [{ clamp with callable := true }]
    uses := [.address "la_clamp" 12] },
  { cls := "inline_function/deduced_result_changed", edit := "function_deduces_another_type"
    old := fns [ratio], new := fns [{ ratio with result := .double }]
    uses := [.call "la_ratio" 7 false] },
  { cls := "header_file/declaration_became_conditional", edit := "declaration_behind_macro"
    old := fns [legacy], new := { functions := [(legacy, some "LA_ENABLE_LEGACY")] }
    uses := [.call "la_legacy" 1 false] }]

/-! ## Constraints, assertions, conditional explicit -/

private def tmpl (t : Template) : Header := { templates := [t] }
private def lane : Template := { name := "LaLane", members := [{ name := "width", value := 8 }] }
private def track : Template :=
  { name := "LaTrack", members := [{ name := "gauge", needs := .atMost 4, value := 3 }] }
private def span : Template := { name := "LaSpan", explicitIf := some (.atLeast 9) }

private def templateEdits : List LangEdit := [
  { cls := "concept/member_constraint_added", edit := "member_constraint_added"
    old := tmpl lane
    new := tmpl { lane with members := [{ name := "width", needs := .atLeast 4, value := 8 }] }
    uses := [.instance "LaLane" .char, .member "LaLane" .char "width"] },
  { cls := "concept/member_constraint_removed", edit := "member_constraint_removed"
    old := tmpl track
    new := tmpl { track with members := [{ name := "gauge", value := 3 }] }
    uses := [.instance "LaTrack" .int, .member "LaTrack" .int "gauge"] },
  { cls := "concept/constraint_added", edit := "class_constraint_added"
    old := tmpl { name := "LaSlot" }, new := tmpl { name := "LaSlot", needs := .atLeast 4 }
    uses := [.instance "LaSlot" .char] },
  { cls := "template/static_assert_added", edit := "class_static_assert_added"
    old := tmpl { name := "LaBounded" }
    new := tmpl { name := "LaBounded", asserts := [.atLeast 4] }
    uses := [.instance "LaBounded" .char] },
  { cls := "template/static_assert_removed", edit := "class_static_assert_removed"
    old := tmpl { name := "LaChecked", asserts := [.atMost 8] }
    new := tmpl { name := "LaChecked" }
    uses := [.instance "LaChecked" .char] },
  { cls := "special_member/explicit_condition_changed", edit := "ctor_explicit_condition_changed"
    old := tmpl span, new := tmpl { span with explicitIf := some (.atLeast 3) }
    uses := [.convert "LaSpan" .int] }]

/-! ## Symbols -/

private def metres : Fn :=
  { name := "operator\"\"_lam", takes := .llong, result := .llong, body := .times 100,
    exported := true }
private def kilometres : Fn := { metres with name := "operator\"\"_lakm", body := .times 1000 }
private def probe : Fn := { name := "la_probe", body := .plus 1, exported := true }
private def cursor : Fn :=
  { name := "LaCursor::peek", body := .plus 3, exported := true, object := some (.implicit true) }
private def level : Fn :=
  { name := "lc_level", body := .plus 1, exported := true, label := some "lc_level_v1" }
/-- `typedef __typeof__(lc_unit) lc_unit_t;` for an object of type `t`; a C symbol
is the name alone. -/
private def twice (t : Ty) : Fn :=
  { name := "lc_twice", takes := t, result := t, body := .times 2, exported := true,
    label := some "lc_twice" }

private def issue (copied : Bool) : Fn :=
  { name := "la_issue", result := .handle copied, body := .plus 0, exported := true }
private def openInt : Fn := { name := "LaPort::open(int)", body := .plus 1, exported := true }
private def openDouble : Fn :=
  { name := "LaPort::open(double)", takes := .double, body := .plus 1, exported := true }
private def gloss : Fn := { name := "la_paint::la_gloss", body := .plus 1 }

private def meter : Fn :=
  { name := "la_meter", takes := .void, body := .value 5, exported := true }

private def symbolEdits : List LangEdit := [
  { cls := "variable/tls_initialization_change", edit := "constinit_dropped_from_tls"
    old := fns [meter], new := fns [{ meter with ready := false }]
    uses := [.call "la_meter" 0 true] },
  { cls := "special_member/copy_enabled", edit := "copy_enabled_for_a_result"
    old := fns [issue false], new := fns [issue true], uses := [.call "la_issue" 4 false] },
  { cls := "method/undeleted", edit := "deleted_overload_defined"
    old := fns [openInt], new := fns [openInt, openDouble]
    uses := [.call "LaPort::open(int)" 3 false] },
  { cls := "using_declaration/using_directive_added", edit := "using_directive_brought_in"
    old := fns [gloss], new := fns [gloss, { gloss with name := "la_gloss" }]
    uses := [.call "la_paint::la_gloss" 2 false] },
  { cls := "operator_function/literal_operator_added", edit := "literal_operator_added"
    old := fns [metres], new := fns [metres, kilometres]
    uses := [.call "operator\"\"_lam" 5 true] },
  { cls := "operator_function/literal_operator_removed", edit := "literal_operator_removed"
    old := fns [metres], new := fns []
    uses := [.call "operator\"\"_lam" 5 true] },
  { cls := "attribute/abi_tag_change", edit := "function_abi_tag_added"
    old := fns [probe], new := fns [{ probe with tags := ["v2"] }]
    uses := [.call "la_probe" 2 true] },
  { cls := "method/object_parameter_explicit", edit := "method_object_parameter_explicit"
    old := fns [cursor], new := fns [{ cursor with object := some .explicit }]
    uses := [.call "LaCursor::peek" 1 true] },
  { cls := "function/asm_label_change", edit := "asm_name_changed"
    old := fns [level], new := fns [{ level with label := some "lc_level_v2" }]
    uses := [.call "lc_level" 2 true] },
  { cls := "typedef/operand_type_changed", edit := "typeof_operand_retyped"
    old := fns [twice .int], new := fns [twice .double]
    uses := [.call "lc_twice" 3 false] }]

/-! ## Records handed to the library -/

private def handing (fn : Fn) (r : Record) (reads : Option (List String)) : Header :=
  { functions := [(fn, none)], records := [r], handed := [(fn.name, r.name, reads)] }

private def key : Fn := { name := "la_key", body := .value 7, exported := true }
private def node (shares : Bool) : Record :=
  { name := "LaNode", fields := [{ name := "less", ty := .empty, shares }, { name := "key", ty := .int }] }
private def clear : Fn := { name := "lc_clear", body := .value 0, exported := true }
private def packet (e : Extent) : Record :=
  { name := "lc_packet", fields := [{ name := "used", ty := .int }, { name := "data", ty := .char, extent := e }] }

private def recordEdits : List LangEdit := [
  { cls := "struct/no_unique_address_change", edit := "empty_member_shares_storage"
    old := handing key (node false) (some ["key"])
    new := handing key (node true) (some ["key"])
    uses := [.call "la_key" 0 false] },
  { cls := "struct/flexible_array_change", edit := "flexible_array_became_one"
    old := handing clear (packet .flexible) none, new := handing clear (packet (.array 1)) none
    uses := [.call "lc_clear" 0 false] }]

/-! ## Coroutine types -/

private def finish : Fn := { name := "la_finish", body := .value 6, exported := true }
private def value : Field := { name := "value", ty := .int }
private def task (p : Promise) : Header :=
  { functions := [(finish, none)], handed := [("la_finish", p.name, some ["value"])], promises := [p] }
private def promise : Promise := { name := "LaTask", fields := [value], takes := .int }
private def runsTask : List Use := [.coReturn "LaTask" .int, .call "la_finish" 0 false]

private def coroutineEdits : List LangEdit := [
  { cls := "coroutine/promise_layout_changed", edit := "coroutine_promise_grew"
    old := task promise
    new := task { promise with fields := [{ name := "owner", ty := .text }, value] }
    uses := runsTask },
  { cls := "coroutine/promise_interface_changed", edit := "coroutine_result_retyped"
    old := task promise, new := task { promise with takes := .text }
    uses := runsTask },
  { cls := "coroutine/awaiter_changed", edit := "awaiter_result_changed"
    old := { awaits := [("LaEvent", .int, 6)] }, new := { awaits := [("LaEvent", .void, 0)] }
    uses := [.await "LaEvent" .int] }]

/-! ## Names and header files -/

private def tree (fs : List File) : Header := { files := fs }
private def main_ (includes : List String) (offers : List Names := []) : File :=
  { name := "edit_seed.h", includes, offers }

private def modes : List String := ["slow", "fast"]
private def engine (using_ : Bool) : Header := tree [main_ []
  [{ scope := "LaMode", names := modes },
   { scope := "LaEngine", names := if using_ then modes else [] }]]
private def horn (using_ : Bool) : Header := tree [main_ []
  [{ scope := "LaTone", names := ["low", "high"] },
   { scope := "LaHorn", names := "volume" :: if using_ then ["low", "high"] else [] }]]
private def oldName (guard : Option String) : Header := tree [main_ []
  [{ scope := "", names := ["lc_old_t"], guard }, { scope := "", names := ["lc_new"] }]]

private def text : File := { name := "lh_text.h", offers := [{ scope := "", names := ["lh_text_t"] }] }
private def units : File := { name := "lh_units.h", offers := [{ scope := "", names := ["lh_metres_t"] }] }
private def shapes : File := { name := "lh_shapes.h", offers := [{ scope := "", names := ["lh_shape_t"] }] }

private def fileEdits : List LangEdit := [
  { cls := "using_declaration/using_enum_removed", edit := "using_enum_removed"
    old := engine true, new := engine false
    uses := [.name ["edit_seed.h"] "LaEngine" "fast"] },
  { cls := "using_declaration/using_enum_added", edit := "using_enum_added"
    old := horn false, new := horn true
    uses := [.name ["edit_seed.h"] "LaHorn" "volume", .name ["edit_seed.h"] "LaTone" "high"] },
  { cls := "header_file/include_removed", edit := "own_include_dropped"
    old := tree [main_ ["lh_units.h"], units], new := tree [main_ [], units]
    uses := [.name ["edit_seed.h"] "" "lh_metres_t"] },
  { cls := "header_file/include_added", edit := "own_include_added"
    old := tree [main_ [], units], new := tree [main_ ["lh_units.h"], units]
    uses := [.name ["edit_seed.h", "lh_units.h"] "" "lh_metres_t"] },
  { cls := "header_file/header_removed", edit := "header_merged_into_another"
    old := tree [main_ ["lh_text.h"], text], new := tree [main_ [] text.offers]
    uses := [.name ["edit_seed.h", "lh_text.h"] "" "lh_text_t"] },
  { cls := "header_file/header_added", edit := "header_added_beside"
    old := tree [main_ [] text.offers], new := tree [main_ ["lh_shapes.h"] text.offers, shapes]
    uses := [.name ["edit_seed.h"] "" "lh_text_t"] },
  { cls := "header_file/declaration_became_conditional", edit := "c_declaration_behind_macro"
    old := oldName none, new := oldName (some "LC_ENABLE_OLD")
    uses := [.name ["edit_seed.h"] "" "lc_old_t", .name ["edit_seed.h"] "" "lc_new"] }]

def edits : List LangEdit :=
  functionEdits ++ templateEdits ++ symbolEdits ++ recordEdits ++ coroutineEdits ++ fileEdits

def rows : List Row := edits.map LangEdit.row

/-- Every old client compiles, links and runs against its own release. -/
theorem edits_wellFormed : edits.all LangEdit.wellFormed = true := by decide

end AbiLean.ApiBasis.Language
