import AbiLean.ApiBasis.Layout
import AbiLean.ApiBasis.TemplateModel

/-!
# Declarations beside the basis, judged by the same rules

One row of the basis shows one instance of a rule. The declarations here are
others of the same rule: `abiforge/model/api_witnesses.py` compiles each pair,
and `python -m abiforge.run.api_witnesses` compares what gcc and clang show
with the outcomes computed here (`formal/fixtures/api_witnesses.csv`).
-/
namespace AbiLean.ApiBasis.Witnesses

/-- A witness by name: its outcomes, and whether its old side is a client. -/
structure Witness where
  name : String
  old : OldClient
  rebuilt : Rebuilt
  valid : Bool

def Witness.csv (w : Witness) : String := s!"{w.name},{w.old.text},{w.rebuilt.text}"

/-! ## Classes -/

section Classes
open AbiLean.ApiBasis.Class

private def classes (name : String) (old new : Program) (uses : List Class.Use) : Witness :=
  let e : Edit Class.iface := ⟨"", name, old, new, uses⟩
  ⟨name, e.row.old, e.row.rebuilt, e.wellFormed⟩

/-- `Base` ends in four padding bytes; the client reads a member behind them. -/
private def base (name : String) (methods : List Method) (nonPublic : List String := []) :
    Witness :=
  classes ("base_" ++ name) (padded [])
    ((padded methods).map fun d => if d.name = "Base" then { d with nonPublic } else d)
    [.make "Derived", .field "Derived" "c"]

private def assign : Method := { id := id assignName [.ref (.const (.named "Base"))] }
private def moveAssign : Method := { id := id "=&&" [.rref (.named "Base")] }
private def defaulted (m : Method) : Method := { m with defaulted := true }
private def inlined (m : Method) : Method := { m with inline := true }

private def padding : List Witness := [
  base "declares_destructor" [dtor],
  base "defaults_destructor" [defaulted dtor],
  base "declares_copy_assignment" [assign],
  base "defaults_copy_assignment" [defaulted assign],
  base "declares_move_assignment" [moveAssign],
  base "declares_constructor" [ctor],
  base "defaults_constructor" [defaulted ctor],
  base "member_became_private" [] ["b"],
  base "member_became_protected" [] ["b"],
  base "declares_method" [fn "sum" []]]

private def work (part : List Method) : Program :=
  [cls "Part" [] ["part"] part, cls "Maker" [] [] [vdtor, vfn "make"],
   { cls "Work" [pub "Maker", pub "Part"] [] [ctor, vfn "load"] with constructed := true }]
private def deep (part : List Method) : Program :=
  work part ++ [{ cls "Deep" [pub "Work"] ["d"] [ctor] with constructed := true }]
private def two (bases : List String) : Program :=
  [cls "M" [] [] [vfn "m"], cls "A" [] [] [{ vfn "f" with value := 3 }],
   cls "B" [] [] [{ vfn "f" with value := 1 }],
   { cls "C" (bases.map pub) [] [ctor] with constructed := true }]

private def deriving' (name of : String) (old new : Program) (overrides : List Id) : Witness :=
  classes name old new [.derive of overrides]

private def copied : List Witness := [
  deriving' "second_base_virtual_appended" "Work" (work [vdtor]) (work [vdtor, vfn "paint"])
    [id "load"],
  deriving' "second_base_virtual_inserted" "Work" (work [vdtor, vfn "paint"])
    (work [vdtor, vfn "ink", vfn "paint"]) [id "load"],
  deriving' "inherited_second_base_virtual_appended" "Deep" (deep [vdtor])
    (deep [vdtor, vfn "paint"]) [id "load"],
  deriving' "second_bases_swapped" "C" (two ["M", "A", "B"]) (two ["M", "B", "A"]) [id "m"]]

private def job (methods : List Method) : Program := [cls "Job" [] ["a"] methods]
private def rooted (d : Method) : Program :=
  [cls "Root" [] [] [d], cls "Job" [pub "Root"] ["a"]]
private def roots (g : Method) : Program :=
  [cls "Root" [] [] [vfn "f", g], cls "Job" [pub "Root"] ["a"]]
private def usesJob : List Class.Use := [.make "Job", .field "Job" "a"]

private def definitions : List Witness := [
  classes "called_class_hidden" [cls "Plug" [] ["a"] [fn "stop"]]
    [{ cls "Plug" [] ["a"] [fn "stop"] with hidden := true }]
    [.make "Plug", .callOn "Plug" (id "stop")],
  classes "destructor_became_inline" (job [dtor]) (job [inlined dtor]) usesJob,
  classes "constructor_became_inline" (job [ctor]) (job [inlined ctor]) usesJob,
  classes "base_destructor_became_inline" (rooted dtor) (rooted (inlined dtor)) usesJob,
  classes "inherited_virtual_became_inline" (roots (vfn "g")) (roots (inlined (vfn "g")))
    [.make "Job", .callVia "Job" (id "f")],
  classes "library_stopped_constructing_inline_class"
    [{ cls "Job" [] [] [inlined (vfn "run")] with constructed := true }]
    [cls "Job" [] [] [inlined (vfn "run")]] [.make "Job", .callVia "Job" (id "run")],
  classes "override_answers_differently" (disc []) (disc [{ fn "area" [] with value := 9 }])
    [.make "Disc", .callOn "Disc" (id "area" [])]]

end Classes

/-! ## Calls of functions: overloads, conversions, versions -/

section Functions
open AbiLean.ApiBasis.Export AbiLean.ApiBasis.Ty

private def functions (name : String) (old new : Export.Header) (uses : List ApiBasis.Use) : Witness :=
  let e : Edit Export.iface := ⟨"", name, old, new, uses⟩
  ⟨name, e.row.old, e.row.rebuilt, e.wellFormed⟩

private def pick (p : Ty) (answer : Int) : Func :=
  { decl := { name := "pick", params := [p], value := answer } }

/-- `pick(new)` is declared beside `pick(old)`, and answers something else. -/
private def overload (name : String) (old new : Ty) (given : Arg) : Witness :=
  functions ("overload_" ++ name) [pick old 1] [pick old 1, pick new 2] [.call [] "pick" [given]]

private def lvalue (t : Ty) : Arg := { ty := t, lvalue := true }
private def rvalue (t : Ty) : Arg := { ty := t }
private def constRef (t : Ty) : Ty := .ref (.const t)

private def overloads : List Witness := [
  overload "value_beside_const_reference" .int (constRef .int) (rvalue .int),
  overload "char_prefers_promotion" .int .double (rvalue .char),
  overload "bool_prefers_promotion" .int .long (rvalue .bool),
  overload "char_between_conversions" .long .double (rvalue .char),
  overload "lvalue_prefers_reference" (constRef .int) (.ref .int) (lvalue .int),
  overload "rvalue_ignores_reference" (constRef .int) (.ref .int) (rvalue .int),
  overload "rvalue_prefers_rvalue_reference" (constRef .int) (.rref .int) (rvalue .int),
  overload "lvalue_value_beside_reference" .int (.ref .int) (lvalue .int),
  overload "pointer_prefers_no_qualification" (.ptr (.const .char)) (.ptr .char)
    (rvalue (.ptr .char)),
  overload "pointer_prefers_void_to_bool" .bool (.ptr .void) (rvalue (.ptr .int)),
  overload "converted_value_beside_reference" .long (constRef .long) (rvalue .int),
  overload "converted_temporary_prefers_rvalue" (constRef .long) (.rref .long) (rvalue .int)]

private def result (name : String) (old new to : Ty) : Witness :=
  functions ("result_" ++ name) [cxx "give" [] old] [cxx "give" [] new] [call "give" [] to]
private def argument (name : String) (old new given : Ty) : Witness :=
  functions ("argument_" ++ name) [cfn "take" [old]] [cfn "take" [new]]
    [.call [] "take" [lvalue given]]

private def conversions : List Witness := [
  result "pointee_const_removed" (.ptr (.const .char)) (.ptr .char) (.ptr (.const .char)),
  result "pointee_const_added" (.ptr .char) (.ptr (.const .char)) (.ptr .char),
  result "pointer_read_as_void" (.ptr .char) (.ptr .void) (.ptr (.const .void)),
  result "const_pointer_read_as_void" (.ptr .int) (.ptr (.const .int)) (.ptr .void),
  argument "became_void" (.ptr .char) (.ptr .void) (.ptr .char),
  argument "inner_const_added" (.ptr (.ptr .char)) (.ptr (.ptr (.const .char)))
    (.ptr (.ptr .char)),
  argument "every_const_added" (.ptr (.ptr .char)) (.ptr (.const (.ptr (.const .char))))
    (.ptr (.ptr .char))]

private def versioned (name : String) (old new : List String × List String) : Witness :=
  let lib (n : List String × List String) : Export.Header :=
    [{ cfn "vget" [.int] with nodes := n.1 }, { cfn "wget" [.int] with nodes := n.2 }]
  functions name (lib old) (lib new) [call "vget" [.int]]

private def versions : List Witness := [
  versioned "symbol_versions_introduced" ([], []) (["V1"], ["V1"]),
  versioned "symbol_versions_dropped" (["V1"], ["V1"]) ([], []),
  versioned "symbol_moved_node" (["V1"], ["V1"]) (["V2"], ["V1"]),
  versioned "symbol_left_its_node" (["V1"], ["V1"]) ([], ["V1"]),
  versioned "node_replaced" (["V1"], ["V1"]) (["V2"], ["V2"])]

end Functions

/-! ## Templates -/

section TemplateCalls
open AbiLean.ApiBasis.Templates

private def template (name : String) (old new : Templates.Header) (uses : List Templates.Use) : Witness :=
  let e : TmplEdit := ⟨"", name, { header := old }, { header := new }, uses⟩
  ⟨"template_" ++ name, e.row.old, e.row.rebuilt, e.wellFormed⟩

private def T : Term := .var 0
private def g (takes : List Term) (answer : Int) : FnT :=
  { name := "g", takes, body := .lit answer }
private def three : List Templates.Use := [.call "g" [(.int, 3)]]
private def pointer : List Templates.Use := [.call "g" [(.ptr .int, 0)]]

/-- *new* is declared beside *old*. -/
private def beside (name : String) (old new : FnT) (uses : List Templates.Use := three) :
    Witness :=
  template name { functions := [old] } { functions := [old, new] } uses

private def spec (form : List Term) (v : Int) : Pattern := { form, constants := [("v", .lit v)] }
private def keyed (specs : List Pattern) : Templates.Header :=
  { classes := [⟨"K", [{}, {}], spec [] 1, specs⟩] }

private def templates : List Witness := [
  beside "defaulted_overload_ties" (g [T] 2) { g [T, T] 9 with defaults := [.lit 2] },
  beside "const_reference_ties" (g [T] 2) (g [.ref (.const T)] 9),
  beside "reference_ignores_rvalue" (g [T] 2) (g [.ref T] 9),
  beside "pack_is_less_specialized" (g [T] 2)
    { g [T] 9 with params := [{ pack := true }], pack := true },
  beside "fixed_beats_pack" { g [T] 2 with params := [{ pack := true }], pack := true }
    { g [T, .var 1] 9 with params := [{}, { pack := true }], pack := true }
    [.call "g" [(.int, 3), (.int, 4)]],
  beside "pointer_prefers_no_qualification" (g [.ptr (.const T)] 2) (g [.ptr T] 9) pointer,
  beside "pointer_beats_value" (g [T] 2) (g [.ptr T] 9) pointer,
  template "pointee_const_added" { functions := [g [.ptr T] 2] }
    { functions := [g [.ptr (.const T)] 2] } pointer,
  template "partial_specializations_tie" (keyed [spec [.ptr T, .int] 2])
    (keyed [spec [.ptr T, .int] 2, spec [.ptr .int, T] 3])
    [.constant "K" [.ptr .int, .int] "v"]]

end TemplateCalls

def all : List Witness :=
  padding ++ copied ++ definitions ++ overloads ++ conversions ++ versions ++ templates

/-- Every old side is a client that builds, links and runs. -/
theorem old_sides_valid : all.all (·.valid) = true := by decide +kernel

end AbiLean.ApiBasis.Witnesses
