import AbiLean.ApiBasis.NameModel

/-!
# What a class says beside its functions, and the names a header offers

One edit per class of `class`, `hidden_friend`, `using_declaration`,
`inline_namespace`, `deprecation` and `attribute`, on the declarations
`abiforge/model/api_basis/names.py` compiles. The operators of other seeds that
generate a class are listed with their own declarations.
-/
namespace AbiLean.ApiBasis.Names

/-- A function of the library, returning `int`. -/
private def f (scope : Scope) (name : String) (params : List Ty) (value : Int) : Decl :=
  { fn := { scope, name, params, value } }

/-- A non-static member function. -/
private def m (cls : Scope) (name : String) (params : List Ty) (value : Int) : Decl :=
  { fn := { scope := cls, name, params, value, member := true } }

private def ctor (cls : Scope) (params : List Ty := []) : Decl :=
  { fn := { scope := cls, name := constructor, params, ret := .void, member := true } }

private def Decl.with (d : Decl) (attrs : List Attr) : Decl := { d with attrs }
private def Decl.inline_ (d : Decl) : Decl := { d with fn := { d.fn with placement := .client } }
private def Decl.friend_ (d : Decl) (cls : Scope) : Decl := { d with friendOf := some cls }

private def c (path : Scope) (fields : List Field := []) : Cls := { path, fields }
private def ref (n : String) : Ty := .ref (.const (.named n))
private def int : Given := .value { ty := .int }

private def one (cls edit : String) (old new : Header) (uses : List Use) : NameEdit :=
  ⟨cls, edit, old, new, uses, []⟩

/-! ## Class facts -/

private def vault (friends : List Scope) : Header :=
  { classes := [{ c ["NaVault"] [{ name := "code", access := .priv }] with friends }]
    decls := [ctor ["NaVault"], m ["NaVault"] "open" [] 3] }

private def peer (friends : List Scope) : Header :=
  { classes := [{ c ["NaCache"] [{ name := "count", access := .priv }] with friends }]
    decls := [ctor ["NaCache"], m ["NaCache"] "hits" [] 4] }

private def valve (friends : List Scope) : Header :=
  { classes := [{ c ["NaPump"] [{ name := "rate", access := .priv }] with friends }, c ["NaValve"]]
    decls := [Decl.inline_ (ctor ["NaPump"] [.int]), Decl.inline_ (m ["NaPump"] "flow" [] 5),
      m ["NaValve"] "read" [ref "NaPump"] 5] }

/-- A class of data members and one function that takes it. -/
private def taking (cls fn : String) (fields : List Field) (attrs : List Attr := []) : Header :=
  { classes := [{ c [cls] fields with attrs }], decls := [f [] fn [ref cls] 1] }

private def opts (init : Option Int) :=
  taking "NaOpts" "na_run" [{ name := "depth" }, { name := "mode", init }]
private def limits (init : Option Int) :=
  taking "NaLimits" "na_area" [{ name := "depth", init := some 4 }, { name := "width", init }]
private def cell (value : Field) := taking "NaCell" "na_cell" [value]
private def useCell : List Use :=
  [.aggregate ["NaCell"] 1, .pointer ["NaCell"] "value", .call ["na_cell"] [.object ["NaCell"]]]

private def status (attrs : List Attr) : Header :=
  { classes := [{ c ["NaStatus"] [{ name := "code" }] with attrs }]
    decls := [{ fn := { name := "na_open", params := [.int], ret := .named "NaStatus" } },
      Decl.inline_ (m ["NaStatus"] "ok" [] 1)] }

private def pair (key : String) : Header :=
  { classes := [{ c ["NaPair"] [{ name := "a" }, { name := "b" }] with key }]
    decls := [f [] "na_sum" [ref "NaPair"] 3] }

private def gauge (access : Access) : Header :=
  { classes := [c ["NaGauge"] [{ name := "level" }, { name := "raw", access }]]
    decls := [ctor ["NaGauge"]] }

private def map (nested : List String) : Header :=
  { classes := c ["NaMap"] :: nested.map fun n => c ["NaMap", n] [{ name := "key" }]
    decls := [{ m ["NaMap"] "size" [] 8 with fn.constQual := true }] }

private def frame (kind : Access) : Header :=
  { classes := [c ["NaHead"] [{ name := "id" }, { name := "kind", ty := .char, access := kind }],
      { c ["NaFrame"] [{ name := "flag", ty := .char }] with bases := [["NaHead"]] }]
    decls := [f [] "na_flag" [ref "NaFrame"] 17] }

private def sink (isPure : Bool) : Header :=
  { classes := [c ["NaSink"]]
    decls := [ctor ["NaSink"], { m ["NaSink"] "write" [.int] 4 with isPure }] }

private def tariff (night : List Decl) : Header :=
  { classes := [c ["NaTariff"], { c ["NaNight"] [{ name := "hour" }] with bases := [["NaTariff"]] }]
    decls := m ["NaTariff"] "rate" [.int] 3 :: night }

private def hide (derived : List Decl) : Header :=
  { classes := [c ["NmHb"], { c ["NmHd"] [{ name := "z" }] with bases := [["NmHb"]] }]
    decls := m ["NmHb"] "g" [.int] 2 :: derived }

private def widget (isFinal : Bool) : Header :=
  { classes := [{ c ["Widget"] [{ name := "v" }] with isFinal }]
    decls := [ctor ["Widget"], m ["Widget"] "get" [] 10] }

private def sealed_ (isFinal : Bool) : Header :=
  { classes := [{ c ["Sealed"] [{ name := "s" }] with isFinal }]
    decls := [m ["Sealed"] "get" [] 1, m ["Sealed"] "v" [] 2] }

private def calculator (field : Access) (isMutable : Bool) : Header :=
  { classes := [c ["Calc"] [{ name := "field", access := field }, { name := "cache", isMutable }]]
    decls := [m ["Calc"] "n" [.int] 1] }

private def reader (friends : List Scope) : Header :=
  { classes := [{ c ["NmFr"] [{ name := "v", access := .priv }] with friends }] }

def classEdits : List NameEdit := [
  one "class/friend_class_added" "friend_class_granted" (vault []) (vault [["NaAuditor"]])
    [.construct ["NaVault"] [], .method ["NaVault"] "open" []],
  one "class/friend_class_removed" "friend_class_withdrawn" (peer [["NaCacheTest"]]) (peer [])
    [.method ["NaCache"] "hits" [], .befriended ["NaCacheTest"] ["NaCache"] "count"],
  one "class/friend_class_removed" "library_friend_withdrawn" (valve [["NaValve"]]) (valve [])
    [.construct ["NaPump"] [int], .method ["NaPump"] "flow" [],
      .method ["NaValve"] "read" [.object ["NaPump"]]],
  one "class/friend_class_removed" "class_template_friend_dropped" (reader [["NmReader"]])
    (reader []) [.befriended ["NmReader"] ["NmFr"] "v"],
  one "class/member_initializer_added" "member_initializer_gained" (opts none) (opts (some 2))
    [.aggregate ["NaOpts"] 1, .call ["na_run"] [.object ["NaOpts"]]],
  one "class/member_initializer_changed" "member_initializer_revalued" (limits (some 3))
    (limits (some 5)) [.aggregate ["NaLimits"], .call ["na_area"] [.object ["NaLimits"]]],
  one "class/member_initializer_removed" "member_initializer_lost" (limits (some 3))
    (limits none) [.aggregate ["NaLimits"], .call ["na_area"] [.object ["NaLimits"]]],
  one "class/attribute_change" "class_became_nodiscard" (status []) (status [.nodiscard])
    [.call ["na_open"] [int] true, .method ["NaStatus"] "ok" []],
  one "class/attribute_change" "class_gained_abi_tag" (taking "NaToken" "na_spend" [{ name := "v" }])
    (taking "NaToken" "na_spend" [{ name := "v" }] [.abiTag "v2"])
    [.aggregate ["NaToken"] 1, .call ["na_spend"] [.object ["NaToken"]]],
  one "class/class_key_change" "class_key_respelled" (pair "struct") (pair "class")
    [.write ["NaPair"] "a" false, .call ["na_sum"] [.object ["NaPair"]]],
  one "class/field_access_widened" "field_access_opened" (gauge .priv) (gauge .pub)
    [.construct ["NaGauge"] [], .read ["NaGauge"] "level"],
  one "class/field_access_narrowed" "field_access_narrowed" (calculator .pub false) (calculator .priv false)
    [.read ["Calc"] "field", .method ["Calc"] "n" [int]],
  one "class/field_mutable_change" "field_became_mutable" (calculator .pub false) (calculator .pub true)
    [.write ["Calc"] "cache" false, .method ["Calc"] "n" [int]],
  one "class/field_mutable_change" "field_mutable_dropped"
    (taking "NaQuota" "na_quota" [{ name := "hits", isMutable := true }, { name := "cap" }])
    (taking "NaQuota" "na_quota" [{ name := "hits" }, { name := "cap" }])
    [.write ["NaQuota"] "hits" true, .call ["na_quota"] [.object ["NaQuota"]]],
  one "class/field_cv_change" "field_const_gained" (cell { name := "value" })
    (cell { name := "value", isConst := true }) useCell,
  one "class/field_cv_change" "field_volatile_gained" (cell { name := "value" })
    (cell { name := "value", isVolatile := true }) useCell,
  one "class/field_cv_change" "field_const_dropped"
    (taking "NaPlan" "na_plan" [{ name := "cap", isConst := true }])
    (taking "NaPlan" "na_plan" [{ name := "cap" }])
    [.read ["NaPlan"] "cap", .call ["na_plan"] [.object ["NaPlan"]]],
  one "class/nested_type_added" "nested_type_gained" (map ["Entry"]) (map ["Entry", "Cursor"])
    [.method ["NaMap"] "size" [], .aggregate ["NaMap", "Entry"] 1],
  one "class/nested_type_removed" "nested_type_dropped" (map ["Entry"]) (map [])
    [.method ["NaMap"] "size" [], .aggregate ["NaMap", "Entry"] 1],
  one "class/standard_layout_lost" "field_hidden_lost_standard_layout" (frame .pub) (frame .priv)
    [.write ["NaFrame"] "flag" false, .call ["na_flag"] [.object ["NaFrame"]]],
  one "class/became_abstract" "class_gained_pure_virtual" (sink false) (sink true)
    [.construct ["NaSink"] [], .method ["NaSink"] "write" [int]],
  one "class/base_member_hidden" "base_member_redeclared" (tariff [])
    (tariff [m ["NaNight"] "rate" [.int] 1]) [.method ["NaNight"] "rate" [int]],
  one "class/base_member_hidden" "overload_hides_base_member" (hide [])
    (hide [m ["NmHd"] "g" [.ptr (.const .char)] 1]) [.method ["NmHd"] "g" [int]],
  one "class/final_added" "class_became_final" (widget false) (widget true)
    [.construct ["Widget"] [], .method ["Widget"] "get" [], .derive ["Widget"]],
  one "class/final_removed" "class_lost_final" (sealed_ true) (sealed_ false)
    [.method ["Sealed"] "get" [], .method ["Sealed"] "v" []]
]

/-! ## Friends found by their arguments -/

private def perim := f [] "na_perim" [ref "NaShape"] 8
private def norm := Decl.inline_ (f [] "na_norm" [ref "NaPoint"] 6)
private def describe := Decl.inline_ (f [] "na_describe" [ref "NaMoney"] 5)

private def only (cls : String) (decls : List Decl) : Header :=
  { classes := [c [cls] [{ name := "a" }]], decls }

private def compare_ (cls op : String) : Decl :=
  Decl.friend_ (Decl.inline_ (f [] op [.named cls, .named cls] 1)) [cls]

def friendEdits : List NameEdit := [
  { one "hidden_friend/friend_function_added" "friend_function_captures_call" (only "NaMoney" [])
      (only "NaMoney" [Decl.friend_ describe ["NaMoney"]])
      [.unqualified "na_describe" [.object ["NaMoney"]]] with
    mine := [{ describe with fn := { describe.fn with isTemplate := true, value := 1 } }] },
  one "hidden_friend/friend_function_added" "hidden_friend_added" (only "Cmp" [])
    (only "Cmp" [compare_ "Cmp" "operator<"]) [.write ["Cmp"] "a" false],
  one "hidden_friend/friend_function_removed" "exported_friend_dropped"
    (only "NaShape" [Decl.friend_ perim ["NaShape"]]) (only "NaShape" [])
    [.unqualified "na_perim" [.object ["NaShape"]]],
  one "hidden_friend/friend_function_removed" "hidden_friend_removed"
    (only "Eq" [compare_ "Eq" "operator=="]) (only "Eq" [])
    [.unqualified "operator==" [.object ["Eq"], .object ["Eq"]]],
  one "hidden_friend/friend_became_namespace_scope" "friend_moved_to_namespace_scope"
    (only "NaPoint" [Decl.friend_ norm ["NaPoint"]]) (only "NaPoint" [norm])
    [.unqualified "na_norm" [.object ["NaPoint"]]],
  one "hidden_friend/friend_became_namespace_scope" "exported_friend_declared_at_namespace_scope"
    (only "NaShape" [Decl.friend_ perim ["NaShape"]]) (only "NaShape" [perim])
    [.unqualified "na_perim" [.object ["NaShape"]]]
]

/-! ## Using-declarations, using-directives and namespace aliases -/

private def tok : Header :=
  { classes := [c ["na_core", "Tok"] [{ name := "v" }]]
    decls := [f ["na_core"] "read" [ref "na_core::Tok"] 5, f ["na_api"] "version" [] 2] }
private def useTok : List Use :=
  [.aggregate ["na_core", "Tok"] 1, .call ["na_core", "read"] [.object ["na_core", "Tok"]],
    .call ["na_api", "version"] []]

private def knob : Header :=
  { classes := [c ["NaDial"], { c ["NaKnob"] with bases := [["NaDial"]] }]
    decls := [m ["NaDial"] "set" [.int] 3, m ["NaKnob"] "set" [.double] 103] }

private def derivedG : Header :=
  { classes := [c ["NmUb"], { c ["NmUd"] with bases := [["NmUb"]] }]
    decls := [m ["NmUb"] "g" [.int] 3, m ["NmUd"] "g" [.ptr (.const .char)] 1] }

private def inherit_ : Header :=
  { classes := [c ["NmIb"] [{ name := "v" }], { c ["NmId"] with bases := [["NmIb"]] }]
    decls := [ctor ["NmIb"] [.int]] }

private def source : Header := { classes := [c ["nm_src", "Tok"] [{ name := "v" }]] }
private def v1 : Header := { decls := [Decl.inline_ (f ["nm_v1"] "nm_dir" [] 6)] }
private def impl : Header :=
  { classes := [c ["nm_impl", "Al"] [{ name := "v" }], c ["nm_other", "Bl"] [{ name := "v" }]] }

private def readerIn (ns : String) : Header :=
  { classes := [c [ns, "Reader"] [{ name := "pos" }]], decls := [m [ns, "Reader"] "next" [] 5] }
private def spanIn (ns : String) : Header :=
  { classes := [c [ns, "Span"] [{ name := "lo" }, { name := "hi" }]]
    decls := [Decl.inline_ (m [ns, "Span"] "len" [] 4)] }

private def usingCls (cls : String) := "using_declaration/" ++ cls

def usingEdits : List NameEdit := [
  one (usingCls "using_added") "namespace_using_gained" tok
    { tok with usings := [(["na_api", "Tok"], ["na_core", "Tok"])] } useTok,
  one (usingCls "using_added") "class_using_unhides_base_overload" knob
    { knob with usings := [(["NaKnob", "set"], ["NaDial", "set"])] }
    [.method ["NaKnob"] "set" [int]],
  one (usingCls "using_removed") "using_declaration_dropped"
    { derivedG with usings := [(["NmUd", "g"], ["NmUb", "g"])] } derivedG
    [.method ["NmUd"] "g" [int]],
  one (usingCls "using_removed") "namespace_using_dropped"
    { source with usings := [(["nm_dst", "Tok"], ["nm_src", "Tok"])] } source
    [.aggregate ["nm_dst", "Tok"] 1],
  one (usingCls "inheriting_ctor_removed") "inheriting_constructor_dropped"
    { inherit_ with usings := [(["NmId", constructor], ["NmIb", constructor])] } inherit_
    [.construct ["NmId"] [int]],
  one (usingCls "using_directive_removed") "using_directive_dropped"
    { v1 with directives := [(["nm_api"], ["nm_v1"])] } v1 [.call ["nm_api", "nm_dir"] []],
  one (usingCls "namespace_alias_added") "namespace_alias_gained" tok
    { tok with aliases := [(["na_c"], ["na_core"])] } useTok,
  one (usingCls "namespace_alias_removed") "namespace_alias_dropped"
    { impl with aliases := [(["nm_al"], ["nm_impl"])] } impl [.aggregate ["nm_al", "Al"] 1],
  one (usingCls "namespace_alias_retargeted") "namespace_alias_retargeted"
    { impl with aliases := [(["nm_al"], ["nm_impl"])] }
    { impl with aliases := [(["nm_al"], ["nm_other"])] } [.aggregate ["nm_al", "Al"] 1],
  one (usingCls "entity_moved_with_using") "class_moved_with_using" (readerIn "na_old")
    { readerIn "na_new" with usings := [(["na_old", "Reader"], ["na_new", "Reader"])] }
    [.aggregate ["na_old", "Reader"] 1, .method ["na_old", "Reader"] "next" []],
  one (usingCls "entity_moved_with_using") "header_only_class_moved_with_using" (spanIn "na_was")
    { spanIn "na_now" with usings := [(["na_was", "Span"], ["na_now", "Span"])] }
    [.aggregate ["na_was", "Span"] 2, .method ["na_was", "Span"] "len" []]
]

/-! ## Inline namespaces -/

/-- `name(int)` in each of `at_`, with `inline_` the inline ones among them. -/
private def inside (name : String) (at_ : List Scope) (inline_ : List Scope) : Header :=
  { decls := at_.map fun s => f s name [.int] 4, inlineNs := inline_ }

private def bumped (v : String) : Header :=
  { decls := [f ["lib", v] "f1" [.int] 1, f ["lib", v] "f2" [.int] 2], inlineNs := [["lib", v]] }

def namespaceEdits : List NameEdit := [
  one "inline_namespace/inline_namespace_added" "function_entered_inline_namespace"
    (inside "parse" [["na_fmt"]] []) (inside "parse" [["na_fmt", "v1"]] [["na_fmt", "v1"]])
    [.call ["na_fmt", "parse"] [int]],
  one "inline_namespace/inline_namespace_removed" "function_left_inline_namespace"
    (inside "emit" [["na_out", "v1"]] [["na_out", "v1"]]) (inside "emit" [["na_out"]] [])
    [.call ["na_out", "emit"] [int]],
  one "inline_namespace/inline_namespace_bumped" "inline_namespace_bumped" (bumped "v1")
    (bumped "v2") [.call ["lib", "f1"] [int], .call ["lib", "f2"] [int]],
  one "inline_namespace/namespace_lost_inline" "versioned_namespace_not_inline"
    (inside "load" [["na_io", "v1"]] [["na_io", "v1"]]) (inside "load" [["na_io", "v1"]] [])
    [.call ["na_io", "load"] [int]],
  one "inline_namespace/old_version_kept" "inline_version_added_beside_old"
    (inside "load" [["na_io", "v1"]] [["na_io", "v1"]])
    (inside "load" [["na_io", "v1"], ["na_io", "v2"]] [["na_io", "v2"]])
    [.call ["na_io", "load"] [int]]
]

/-! ## Deprecation and attributes -/

private def relic (a : List Attr) : Header :=
  { classes := [c ["NaRelic"]]
    decls := [Decl.with (ctor ["NaRelic"]) a, Decl.with (m ["NaRelic"] "go" [.int] 2) a] }

private def revived (a : List Attr) : Header :=
  { classes := [{ c ["NaRevived"] with attrs := a }]
    decls := [Decl.with (m ["NaRevived"] "go" [.int] 2) a] }

private def check (a : List Attr) : Header :=
  { classes := [c ["NaCheck"]]
    decls := [Decl.with (m ["NaCheck"] "verify" [.int] 2) a,
      Decl.with (f ["NaCheck"] "probe" [.int] 3) a] }

/-- The edit of the attributes of one free function, which a client calls. -/
private def attrEdit (cls edit : String) (d : Decl) (old new : List Attr) (args : List Given)
    (dropped : Bool := false) : NameEdit :=
  one cls edit { decls := [d.with old] } { decls := [d.with new] } [.call d.path args dropped]

private def text (name : String) (ret : Ty := .int) : Decl :=
  { f [] name [.ptr (.const .char)] 1 with fn.ret := ret }
private def throws (name : String) : Decl :=
  { f [] name [.int] 3 with does := { returns := false } }

def attributeEdits : List NameEdit := [
  attrEdit "deprecation/deprecated_added" "function_deprecated" (f [] "na_legacy" [.int] 1)
    [] [.deprecated] [int],
  one "deprecation/deprecated_added" "class_members_deprecated" (relic []) (relic [.deprecated])
    [.construct ["NaRelic"] [], .method ["NaRelic"] "go" [int]],
  attrEdit "deprecation/deprecated_added" "api_deprecated" (f [] "vget" [.int] 1)
    [] [.deprecated] [int],
  one "deprecation/deprecated_removed" "class_undeprecated" (revived [.deprecated]) (revived [])
    [.aggregate ["NaRevived"], .method ["NaRevived"] "go" [int]],
  attrEdit "deprecation/deprecated_removed" "api_undeprecated" (f [] "old_api" [.int] 1)
    [.deprecated] [] [int],
  attrEdit "attribute/noreturn_added" "noreturn_promised" (throws "na_raise") [] [.noreturn] [int],
  attrEdit "attribute/noreturn_removed" "noreturn_withdrawn" (throws "na_bail")
    [.noreturn] [] [int],
  one "attribute/nodiscard_added" "methods_became_nodiscard" (check []) (check [.nodiscard])
    [.method ["NaCheck"] "verify" [int] true, .call ["NaCheck", "probe"] [int]],
  attrEdit "attribute/nodiscard_added" "result_must_be_used" (f [] "nc_commit" [.int] 2)
    [] [.nodiscard] [int] true,
  attrEdit "attribute/nodiscard_removed" "result_may_be_dropped" (f [] "nc_fetch" [.int] 2)
    [.nodiscard] [] [int],
  attrEdit "attribute/format_added" "format_check_gained" { text "nc_log" with variadic := true }
    [] [.format] [.text [.int], int],
  attrEdit "attribute/value_attribute_added" "function_declared_pure" (text "nc_hash")
    [] [.valueOnly] [.text []],
  attrEdit "attribute/allocation_attribute_change" "allocator_declared_malloc"
    { f [] "nc_alloc" [.long] 4 with fn.ret := .ptr .void } [] [.freshBlock] [int]
]

def edits : List NameEdit :=
  classEdits ++ friendEdits ++ usingEdits ++ namespaceEdits ++ attributeEdits

def rows : List Row := edits.map NameEdit.row

/-- Every old source compiles, links and runs against the old release. -/
theorem old_side_valid : edits.all NameEdit.wellFormed = true := by decide +kernel

/-- A client accepts the edit unless it is built with `-Werror`. -/
def warningOnly (e : NameEdit) : Bool :=
  !(e.outcomes false).2.contains none && (e.outcomes true).2.contains none

/-- The edits that add a warning about something this client does, and no
others. A format check of a matching call is not one. -/
theorem warning_only : edits.all (fun e => warningOnly e ==
    ["class_became_nodiscard", "function_deprecated", "class_members_deprecated",
      "api_deprecated", "methods_became_nodiscard", "result_must_be_used"].contains e.edit) =
    true := by decide +kernel

/-! ## Variants the compiler answers otherwise than a simpler model

`tests/test_api_names_lean_variants.py` compiles and runs each of them. -/

private def tagged (a : List Attr) : Header :=
  { classes := [{ c ["T"] [{ name := "v" }] with attrs := a }]
    decls := [m ["T"] "get" [] 1, { f [] "make" [] 1 with fn.ret := .named "T" }] }
private def tailed (more : List Decl) : Header :=
  { classes := [c ["H"] [{ name := "id" }, { name := "k", ty := .char }],
      { c ["F"] [{ name := "flag", ty := .char }] with bases := [["H"]] }]
    decls := f [] "read" [ref "F"] 1 :: more }
private def holding (inner : String) : Header :=
  { classes := [c ["I"] [{ name := "a" }], c ["J"] [{ name := "a" }, { name := "b" }],
      c ["O"] [{ name := "x" }, { name := "i", ty := .named inner }, { name := "z" }]]
    decls := [f [] "read" [ref "O"] 1] }
private def plain (access : Access) (decls : List Decl) : Header :=
  { classes := [c ["P"] [{ name := "v", access }]], decls }
private def versions (vs : List String) : Header :=
  { classes := vs.map fun v => c ["n", v, "S"] [{ name := "v" }], inlineNs := vs.map (["n", ·]) }
private def derivedOf (isPure : Bool) : Header :=
  { classes := [c ["B"], { c ["D"] with bases := [["B"]] }]
    decls := [{ Decl.inline_ (m ["B"] "w" [] 1) with isPure }] }
/-- The same declarations with `n::v1` inline, or named by a using-directive. -/
private def offering (h : Header) (inline_ : Bool) : Header :=
  if inline_ then { h with inlineNs := [["n", "v1"]] }
  else { h with directives := [(["n"], ["n", "v1"])] }
private def lookedUp : Header :=
  { classes := [c ["n", "S"] [{ name := "v" }]]
    decls := [Decl.inline_ (f ["n", "v1"] "h" [ref "n::S"] 1)] }
private def shadowed : Header :=
  { decls := [f ["n", "v1"] "f" [.int] 1, f ["n"] "f" [.ptr (.const .char)] 2] }

def variants : List NameEdit := [
  one "breaks" "method_of_a_tagged_class" (tagged []) (tagged [.abiTag "v2"])
    [.aggregate ["T"] 1, .method ["T"] "get" []],
  one "breaks" "function_returning_a_tagged_class" (tagged []) (tagged [.abiTag "v2"])
    [.call ["make"] []],
  one "breaks" "tagged_function" { decls := [f [] "g" [] 1] }
    { decls := [Decl.with (f [] "g" [] 1) [.abiTag "v2"]] } [.call ["g"] []],
  one "breaks" "base_gained_a_constructor" (tailed []) (tailed [Decl.inline_ (ctor ["H"])])
    [.write ["F"] "flag" false, .call ["read"] [.object ["F"]]],
  one "breaks" "member_class_grew" (holding "I") (holding "J")
    [.write ["O"] "z" false, .call ["read"] [.object ["O"]]],
  one "rejects" "aggregate_member_became_private" (plain .pub []) (plain .priv [])
    [.aggregate ["P"] 1],
  one "rejects" "aggregate_gained_a_constructor" (plain .pub [])
    (plain .pub [Decl.inline_ (ctor ["P"])]) [.aggregate ["P"] 1],
  one "rejects" "class_in_two_inline_namespaces" (versions ["a"]) (versions ["a", "b"])
    [.aggregate ["n", "S"] 1],
  one "rejects" "base_became_abstract" (derivedOf false) (derivedOf true) [.aggregate ["D"]],
  one "rejects" "directive_brings_no_argument_lookup" (offering lookedUp true)
    (offering lookedUp false) [.unqualified "h" [.object ["n", "S"]]],
  one "rejects" "directive_shadowed_by_an_overload" (offering shadowed true)
    (offering shadowed false) [.call ["n", "f"] [int]]
]

/-- Every variant is a valid client of its old side, and the outcome computed
from the declarations is the one the compiler shows. -/
theorem variants_as_compiled : variants.all (fun e => e.wellFormed &&
    e.cls == (if e.oldOutcome = .breaks then "breaks" else e.row.rebuilt.text)) = true := by
  decide +kernel

end AbiLean.ApiBasis.Names
