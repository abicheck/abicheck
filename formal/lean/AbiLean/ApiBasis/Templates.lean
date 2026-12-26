import AbiLean.ApiBasis.TemplateModel

/-!
# Templates and concepts

The declarations `abiforge/model/api_basis/templates.py` compiles. Each row is
computed from them by the rules in `TemplateModel`.
-/
namespace AbiLean.ApiBasis.Templates

private def T : Term := .var 0
private def head (h : Header) : Release := { header := h }

private def edit (cls name : String) (old new : Release) (uses : List Use) : TmplEdit :=
  { cls := (if cls.any (· == '/') then cls else "template/" ++ cls), edit := name, old, new, uses }

/-- Edits of header-only templates: the library defines nothing of them. -/
private def headers (cls name : String) (old new : Header) (uses : List Use) : TmplEdit :=
  edit cls name (head old) (head new) uses

/-! ## Function templates -/

private def scale : FnT := { name := "tl_scale", body := .mul (.run 0) (.lit 2) }
private def scaleBy : FnT :=
  { name := "tl_scale", takes := [T, T], body := .mul (.run 0) (.run 1) }
private def describe : FnT := { name := "tl_describe", body := .sizeOf T }
private def total : FnT := { name := "tl_total", body := .run 0 }
private def round : FnT := { name := "tl_round", body := .add (.run 0) (.lit 1) }
private def hash : FnT := { name := "tl_hash", body := .run 0 }

private def functions (cls name : String) (old new : List FnT) (uses : List Use) : TmplEdit :=
  headers cls name { functions := old } { functions := new } uses

private def callScale : List Use := [.call "tl_scale" [(.int, 3)]]

private def functionEdits : List TmplEdit := [
  functions "template_added" "tmpl_function_template_added" [scale]
    [scale, { name := "tl_halve", body := .run 0 }] callScale,
  functions "template_removed" "tmpl_function_template_removed" [scale] [] callScale,
  functions "function_template_overloaded" "tmpl_overload_of_other_arity" [scale]
    [scale, scaleBy] callScale,
  functions "function_template_overloaded" "tmpl_overload_more_specialized" [describe]
    [describe, { name := "tl_describe", takes := [.ptr T], body := .lit 1 }]
    [.call "tl_describe" [(.ptr .int, 0)]],
  functions "function_template_signature_changed" "tmpl_function_param_added" [scale]
    [scaleBy] callScale,
  functions "function_template_signature_changed" "tmpl_function_param_defaulted" [scale]
    [{ scaleBy with defaults := [.lit 2] }] callScale,
  functions "function_template_signature_changed" "tmpl_function_param_by_reference" [scale]
    [{ scale with takes := [.ref (.const T)] }] callScale,
  functions "definition_changed" "tmpl_function_body_changed" [scale]
    [{ scale with body := .mul (.run 0) (.lit 3) }] callScale,
  functions "parameter_pack_change" "tmpl_function_became_pack" [total]
    [{ total with params := [{ pack := true }], pack := true, body := .total }]
    [.call "tl_total" [(.int, 3)]],
  functions "specialization_added" "tmpl_function_specialization_added" [round]
    [{ round with declared := [([.double], .run 0)] }] [.call "tl_round" [(.double, 2)]],
  functions "specialization_removed" "tmpl_function_specialization_removed"
    [{ hash with declared := [([.int], .mul (.run 0) (.lit 31))] }] [hash]
    [.call "tl_hash" [(.int, 3)]]
]

/-! ## Class templates the client instantiates -/

private def classes (cls name : String) (old new : List ClassT) (uses : List Use) : TmplEdit :=
  headers cls name { classes := old } { classes := new } uses

private def one (name : String) (p : Pattern) : ClassT := ⟨name, [{}], p, []⟩
private def is (n : Int) (name : String := "value") : List (String × Expr) := [(name, .lit n)]

private def stack : ClassT := one "TlStack"
  { fields := [{ name := "top", ty := T }], functions := [("peek", .run 0), ("empty", .lit 0)] }
private def sink : ClassT := ⟨"TlSink", [], { fields := [⟨"seed", .int, .lit 1⟩] }, []⟩
private def put : FnT := { name := "TlSink::put", body := .add (.run 0) (.lit 1) }
private def peek : FnT := { name := "TlSink::peek", body := .add (.run 0) (.lit (-1)) }
private def skip : FnT := { name := "TlSink::skip", body := .run 0 }
private def kind : ClassT := one "TlKind" { constants := is 1 }
private def limits : ClassT := one "TlLimits" { constants := is 0 "digits" }
private def rank : ClassT := one "TlRank" { constants := is 0 }
private def ring (n : Int) : ClassT :=
  ⟨"TlRing", [{}, { constant := true, default := some (.value n) }],
    { fields := [⟨"slots", T, .arg 1⟩] }, []⟩
private def chunk (ps : List Param) : ClassT :=
  ⟨"TlChunk", ps, { fields := [{ name := "value", ty := T }] }, []⟩
private def grid : ClassT :=
  ⟨"TlGrid", [{ constant := true }], { fields := [⟨"cells", .int, .arg 0⟩] }, []⟩

private def useStack : List Use :=
  [.member "TlStack" [.int] "peek" [5], .member "TlStack" [.int] "empty" [5]]
private def useSink : List Use :=
  [.call "TlSink::put" [(.int, 4)], .call "TlSink::peek" [(.int, 9)]]

private def members (cls name : String) (new : List FnT) : TmplEdit :=
  headers cls name { classes := [sink], functions := [put, peek] }
    { classes := [sink], functions := new } useSink

private def classEdits : List TmplEdit := [
  classes "template_added" "tmpl_class_template_added" [stack]
    [stack, one "TlQueue" { fields := [{ name := "front", ty := T }] }] useStack,
  classes "template_removed" "tmpl_class_template_removed" [stack] [] useStack,
  classes "class_template_member_removed" "tmpl_class_member_removed" [stack]
    [{ stack with primary := { stack.primary with functions := [("peek", .run 0)] } }] useStack,
  classes "param_added_mandatory" "tmpl_class_param_added_mandatory" [stack]
    [{ stack with params := [{}, {}] }] useStack,
  members "member_template_added" "tmpl_member_template_added" [put, peek, skip],
  members "member_template_removed" "tmpl_member_template_removed" [put],
  classes "param_removed" "tmpl_class_param_removed" [chunk [{}, {}]] [chunk [{}]]
    [.sizeOf "TlChunk" [.int, .char]],
  classes "param_retyped" "tmpl_class_param_retyped" [grid]
    [⟨"TlGrid", [{}], { fields := [⟨"cells", .int, .sizeOf T⟩] }, []⟩]
    [.sizeOf "TlGrid" [.value 3]],
  classes "default_argument_change" "tmpl_class_default_changed" [ring 4] [ring 8]
    [.sizeOf "TlRing" [.int]],
  classes "partial_specialization_added" "tmpl_partial_specialization_added" [kind]
    [{ kind with specs := [{ form := [.ptr T], constants := is 2 }] }]
    [.constant "TlKind" [.ptr .int] "value"],
  classes "partial_specialization_removed" "tmpl_partial_specialization_removed"
    [{ rank with specs := [{ form := [.arr T], constants := is 1 }] }] [rank]
    [.constant "TlRank" [.arr .int] "value"],
  classes "specialization_added" "tmpl_class_specialization_added" [limits]
    [{ limits with specs := [{ form := [.char], constants := is 7 "digits" }] }]
    [.constant "TlLimits" [.char] "digits"]
]

/-! ## Class templates in an exported signature -/

private def level (name : String) (ps : List Param) (field : Field) : ClassT :=
  ⟨name, ps, { fields := [field] }, []⟩

private def id : Field := { name := "id", ty := .int }

/-- `name(const cls<args> *)`, before and after an edit of the class. -/
private def exported (cls name fn : String) (args : List Term) (old new : ClassT) : TmplEdit :=
  let proto : List Proto := [{ name := fn, takes := [.spec old.name args] }]
  headers cls name { classes := [old], protos := proto } { classes := [new], protos := proto }
    [.library fn [.spec old.name args] [7]]

private def event (ps : List Param) : ClassT := level "TlEvent" ps id
private def store : ClassT := level "TlStore" [{}] { name := "item", ty := T }
private def gauge : ClassT := level "TlGauge" [{}] { name := "level", ty := T }
private def pen (tag : String) : Header where
  tags := [tag]
  classes := [level "TlPen" [{}] { name := "ink", ty := .int }]
  protos := [{ name := "tl_ink", takes := [.spec "TlPen" [.named tag]] }]

private def signatureEdits : List TmplEdit := [
  exported "parameter_pack_change" "tmpl_class_became_pack" "tl_event_id" [.char]
    (event [{}]) (event [{ pack := true }]),
  exported "param_added_defaulted" "tmpl_class_param_added_defaulted" "tl_event_id" [.char]
    (event [{}]) (event [{}, { default := some .int }]),
  exported "partial_specialization_added" "tmpl_partial_specialization_relayouts"
    "tl_store_read" [.ptr .int] store
    { store with specs := [{
        form := [.ptr T],
        fields := [{ name := "owner", ty := .long }, { name := "item", ty := .ptr T }] }] },
  exported "class_template_layout_changed" "tmpl_class_layout_grew" "tl_level" [.int] gauge
    { gauge with primary := {
        fields := [{ name := "stamp", ty := .long }, { name := "level", ty := T }] } },
  headers "argument_renamed" "tmpl_argument_type_renamed" (pen "TlRed") (pen "TlCrimson")
    [.library "tl_ink" [.spec "TlPen" [.named "TlRed"]] [6]]
]

/-! ## Aliases, variables and deduction guides -/

private def cell (t : Term) : Header := { aliases := [{ name := "TlCell", target := t }] }
private def handle (t : Term) : Header where
  aliases := [{ name := "TlHandle", target := t }]
  protos := [{ name := "tl_deref", takes := [.alias "TlHandle" [.int]] }]
private def width (e : Expr) : Header := { variables := [("tl_width", e)] }
private def wrap (t : Term) : Header where
  classes := [level "TlWrap" [{}] { name := "value", ty := T }]
  guides := [⟨"TlWrap", [.int], [t]⟩]

private def useCell : List Use := [.store "TlCell" [.int]]

private def nameEdits : List TmplEdit := [
  headers "alias_template_added" "tmpl_alias_template_added" (cell (.ptr T))
    { aliases := (cell (.ptr T)).aliases ++ [{ name := "TlConstCell", target := .ptr (.const T) }] }
    useCell,
  headers "alias_template_removed" "tmpl_alias_template_removed" (cell (.ptr T)) {} useCell,
  headers "alias_template_changed" "tmpl_alias_template_retargeted" (cell (.ptr T))
    (cell (.ptr (.const T))) useCell,
  headers "alias_template_changed" "tmpl_alias_template_remangles" (handle (.ptr T))
    (handle (.ptr (.const T))) [.library "tl_deref" [.alias "TlHandle" [.int]] [5]],
  headers "variable_template_changed" "tmpl_variable_template_changed" (width (.sizeOf T))
    (width (.mul (.lit 8) (.sizeOf T))) [.variable "tl_width" [.int]],
  headers "deduction_guide_changed" "tmpl_deduction_guide_retargeted" (wrap .int)
    (wrap .long) [.deduceField "TlWrap" .int]
]

/-! ## Explicit instantiations -/

private def bank (name : String) (externs : List Term) (defined : List Term) : Release where
  header := {
    classes := [one name {
      fields := [{ name := "held", ty := T }]
      functions := [("take", .add (.run 0) (.run 1))] }]
    externs := externs.map fun t => (name, [t]) }
  instances := defined.map fun t => (name, [t])

private def take (name : String) : List Use := [.member name [.int] "take" [3, 2]]

private def instanceEdits : List TmplEdit := [
  edit "extern_template_added" "tmpl_instantiation_declared_extern"
    (bank "TlPool" [] []) (bank "TlPool" [.int] [.int]) (take "TlPool"),
  edit "instantiation_added" "tmpl_instantiation_added"
    (bank "TlBank" [.int] [.int]) (bank "TlBank" [.int, .long] [.int, .long]) (take "TlBank"),
  edit "instantiation_dropped" "tmpl_instantiation_dropped"
    (bank "TlBank" [.int] [.int]) (bank "TlBank" [.int] []) (take "TlBank"),
  edit "extern_template_removed" "tmpl_extern_declaration_removed"
    (bank "TlBank" [.int] [.int]) (bank "TlBank" [] [.int]) (take "TlBank"),
  edit "extern_template_removed" "tmpl_extern_template_withdrawn"
    (bank "TlBank" [.int] [.int]) (bank "TlBank" [] []) (take "TlBank")
]

/-! ## Concepts and constraints -/

private def sized : List (String × List Atom) := [("TlSized", [.minSize 2])]
private def small (n : Nat) : Header where
  concepts := [("TlSmall", [.maxSize n])]
  functions := [{ name := "tl_pack", concepts := ["TlSmall"], body := .run 0 }]
private def wide (n : Nat) : Header where
  functions := [{ name := "tl_pad", atoms := [.minSize n], body := .run 0 }]

private def useSized : List Use := [.concept "TlSized" .short]

private def conceptEdits : List TmplEdit := [
  headers "concept/concept_added" "concept_declared" { concepts := sized }
    { concepts := sized ++ [("TlLarge", [.minSize 16])] } useSized,
  headers "concept/concept_removed" "concept_withdrawn" { concepts := sized } {} useSized,
  headers "concept/concept_tightened" "concept_excludes_client_type" (small 8) (small 4)
    [.call "tl_pack" [(.llong, 3)]],
  headers "concept/concept_relaxed" "constraint_admits_more" (wide 4) (wide 2)
    [.call "tl_pad" [(.int, 3)]]
]

def edits : List TmplEdit :=
  functionEdits ++ classEdits ++ signatureEdits ++ nameEdits ++ instanceEdits ++ conceptEdits

def rows : List Row := edits.map TmplEdit.row

/-- Every old source compiles, links and runs against the old release, and
every new header is valid. -/
theorem old_side_valid : edits.all TmplEdit.wellFormed = true := by decide +kernel

end AbiLean.ApiBasis.Templates
