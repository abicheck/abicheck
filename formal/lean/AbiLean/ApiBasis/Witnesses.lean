import AbiLean.ApiBasis.Layout
import AbiLean.ApiBasis.TemplateModel
import AbiLean.ApiBasis.LanguageModel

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
/-- The same for an object the library hands out. -/
private def member (name : String) (d : Decl → Decl) : Witness :=
  classes ("base_member_" ++ name) (padded [])
    ((padded []).map fun x => if x.name = "Base" then d x else x) [.field "Derived" "c"]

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
  base "declares_method" [fn "sum" []],
  member "became_reference" fun d => { d with references := ["a"] },
  member "initialized" fun d => { d with initialized := ["b"] }]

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

/-! A virtual base is found through the vtable, what is inside it is not. -/

private def shared (inner : List String) (bases : List Base) : Program :=
  [cls "Zone" [] ["zone"], cls "Root" [] ["root"], cls "Base" [pub "Root"] inner,
   { cls "Job" bases ["a"] [ctor] with constructed := true }]
private def viaTable (name : String) (old new : Program) (use : Class.Use) : Witness :=
  classes ("virtual_base_" ++ name) old new [use]

private def answers (own : List Method) : Program :=
  [cls "Root" [] ["root"] [{ vfn "f" with value := 3 }], cls "Left" [virt "Root"] ["left"] own,
   { cls "Job" [pub "Left", virt "Root"] ["a"] with constructed := true }]

private def virtualBases : List Witness := [
  viaTable "member_moved" (shared ["b", "c"] [virt "Base"]) (shared ["c", "b"] [virt "Base"])
    (.field "Job" "b"),
  viaTable "of_base_moved" (shared ["b"] [virt "Base"])
    ((shared ["b"] [virt "Base"]).map fun d =>
      if d.name = "Base" then { d with bases := [pub "Zone", pub "Root"] } else d)
    (.upcast "Job" "Root"),
  viaTable "of_base_kept" (shared ["b"] [virt "Base"]) (shared ["b", "c"] [virt "Base"])
    (.upcast "Job" "Root"),
  viaTable "added_before" (shared ["b"] [virt "Base"]) (shared ["b"] [virt "Zone", virt "Base"])
    (.upcast "Job" "Base"),
  viaTable "added_behind" (shared ["b"] [virt "Base"]) (shared ["b"] [virt "Base", virt "Zone"])
    (.upcast "Job" "Base"),
  deriving' "virtual_bases_swapped" "Job" (shared ["b"] [virt "Zone", virt "Root"])
    (shared ["b"] [virt "Root", virt "Zone"]) [],
  -- The name is hidden, not ambiguous: `Left` overrides the shared `Root::f`.
  viaTable "function_overridden" (answers []) (answers [{ fn "f" with value := 3 }])
    (.callVia "Job" (id "f"))]

private def job (methods : List Method) : Program := [cls "Job" [] ["a"] methods]
private def rooted (d : Method) : Program :=
  [cls "Root" [] [] [d], cls "Job" [pub "Root"] ["a"]]
private def roots (g : Method) : Program :=
  [cls "Root" [] [] [vfn "f", g], cls "Job" [pub "Root"] ["a"]]
private def usesJob : List Class.Use := [.make "Job", .field "Job" "a"]

/-- What code the compiler writes into the client needs beside the class. -/
private def concealed (name cls : String) (p : Program) : Witness :=
  classes (name ++ "_hidden") p (p.map fun d => if d.name = cls then { d with hidden := true } else d)
    [.make "Job"]

private def definitions : List Witness := [
  classes "base_destructor_became_pure"
    [cls "Root" [] [] [vfn "f", vdtor], cls "Job" [pub "Root"] ["a"]]
    [cls "Root" [] [] [vfn "f", { vdtor with pure := true }], cls "Job" [pub "Root"] ["a"]] usesJob,
  concealed "virtual_base_destructor" "Root"
    [cls "Root" [] ["root"] [dtor], cls "Part" [virt "Root"] ["part"] [ctor, dtor],
     cls "Job" [pub "Part"] ["a"]],
  concealed "unwound_base_destructor" "Root"
    [cls "Root" [] ["root"] [dtor], cls "Part" [] ["part"] [ctor],
     cls "Job" [pub "Root", pub "Part"] ["a"] [dtor]],
  concealed "grandparent_type_info" "Root"
    [cls "Root" [] [] [vfn "f"], cls "Part" [pub "Root"] ["part"] [ctor, inlined (vfn "f")],
     cls "Job" [pub "Part"] ["a"]],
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

/-! ## Members of class type: what the compiler writes for the class around them -/

section Parts

private def own (r : Role) (name : String) (ps : List Ty) : Member :=
  { role := r, fn := { scope := ["Part"], name, params := ps, ret := .void, member := true } }
private def make : Member := own .ctor "Part" []
private def copy : Member := own .ctor "Part" [.ref (.const (.named "Part"))]
private def move : Member := own .ctor "Part" [.rref (.named "Part")]
private def assignPart : Member := own .assign "operator=" [.ref (.const (.named "Part"))]
private def quietDtor : Member :=
  let d := own .dtor "~Part" []
  { d with fn := { d.fn with isNoexcept := true } }
private def placed (p : Placement) (m : Member) : Member := { m with fn := { m.fn with placement := p } }
private def byCompiler (m : Member) : Member := { placed .client m with origin := .defaulted }

/-- `struct Part { … }; struct Box { Part p; int a; … }; int take(Box);` -/
private def boxed (part : List Member) (box : List Member := []) : Header :=
  { classes := [{ name := "Part", members := part, fields := [{ ty := .int }] },
      { name := "Box", members := box, fields := [{ ty := .int }], parts := ["Part"] }]
    free := [{ name := "take", params := [.named "Box"] }] }

private def boxes (name : String) (old new : Header) (uses : List Expr) : Witness :=
  let e : ClassEdit := ⟨"", name, old, new, uses⟩
  ⟨name, e.row.old, e.row.rebuilt, e.wellFormed⟩

private def boxDtor : Member :=
  byCompiler { role := .dtor
               fn := { scope := ["Box"], name := "~Box", ret := .void, member := true } }
private def cored (core : List Member) : Header :=
  { classes := [{ name := "Core", members := core, fields := [{ ty := .int }] },
      { name := "Part", parts := ["Core"] }, { name := "Box", parts := ["Part"] }]
    free := [{ name := "take", params := [.named "Box"] }] }
private def coreDtor : Member :=
  { role := .dtor, fn := { scope := ["Core"], name := "~Core", ret := .void, member := true
                           isNoexcept := true } }

private def boxVar : Expr := .var "Box" .direct []
private def aBox (lvalue : Bool) : Arg := { ty := .named "Box", lvalue }

private def parts : List Witness := [
  boxes "aggregate_part_constructor_became_inline" (boxed [make]) (boxed [placed .client make])
    [.var "Box" .copyList []],
  boxes "aggregate_part_constructor_became_explicit" (boxed [make])
    (boxed [{ make with fn := { make.fn with isExplicit := true } }]) [.var "Box" .copyList []],
  boxes "assigned_part_operator_became_inline" (boxed [assignPart])
    (boxed [placed .client assignPart]) [boxVar, .assign "Box" (aBox true)],
  boxes "moved_part_deletes_its_move" (boxed [make, copy]) (boxed [make, copy, placed .deleted move])
    [boxVar, .var "Box" .direct [aBox false]],
  boxes "part_destructor_became_throwing" (boxed [quietDtor])
    (boxed [{ quietDtor with fn := { quietDtor.fn with isNoexcept := false } }])
    [.noexceptOf "Box" []],
  boxes "copied_part_gained_move" (boxed [byCompiler make, byCompiler copy] [boxDtor])
    (boxed [byCompiler make, byCompiler copy, placed .client move] [boxDtor])
    [boxVar, .call "take" [aBox true]],
  boxes "innermost_part_gained_destructor" (cored []) (cored [coreDtor])
    [boxVar, .call "take" [aBox true]]]

end Parts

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
  overload "converted_temporary_prefers_rvalue" (constRef .long) (.rref .long) (rvalue .int),
  overload "lvalue_ignores_similar_rvalue_reference" (.ptr (.const .char))
    (.rref (.ptr (.const .char))) (lvalue (.ptr .char)),
  overload "rvalue_prefers_nonconst" (.rref (.const .int)) (.rref .int) (rvalue .int)]

private def onObject (p : Ty) (refQual : RefQual) (answer : Int) : Func :=
  { decl := { scope := ["Job"], name := "pick", params := [p], member := true, refQual,
              value := answer } }
/-- `pick(new) &&` is declared beside `pick(old)`, and called on a temporary. -/
private def onTemporary (name : String) (new : Ty) : Witness :=
  functions ("member_" ++ name) [onObject .int .none 1] [onObject .int .none 1, onObject new .rvalue 2]
    [.call ["Job"] "pick" [rvalue .int] (some { lvalue := false })]

private def members : List Witness := [
  onTemporary "rvalue_overload_converts" .long, onTemporary "rvalue_overload_ties" (constRef .int)]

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
  template "every_const_added" { functions := [g [.ptr (.ptr T)] 2] }
    { functions := [g [.ptr (.const (.ptr (.const T)))] 2] } [.call "g" [(.ptr (.ptr .int), 0)]],
  beside "undeduced_parameter_is_ignored" (g [T] 2) { g [T] 9 with params := [{}, {}] },
  beside "defaulted_parameter_ties" (g [T] 2)
    { g [T] 9 with params := [{}, { default := some .int }] },
  template "partial_specializations_tie" (keyed [spec [.ptr T, .int] 2])
    (keyed [spec [.ptr T, .int] 2, spec [.ptr .int, T] 3])
    [.constant "K" [.ptr .int, .int] "v"]]

end TemplateCalls

/-! ## Newer constructs -/

section Newer
open AbiLean.ApiBasis.Language

private def newer (name : String) (old new : Language.Header) (uses : List Language.Use) :
    Witness :=
  let e : Language.LangEdit := ⟨"", name, old, new, uses⟩
  ⟨name, e.row.old, e.row.rebuilt, e.wellFormed⟩

private def inHeader (f : Language.Fn) : Language.Header := { functions := [(f, none)] }
private def sharing (n : String) : Language.Field := { name := n, ty := .empty, shares := true }
private def number (n : String) : Language.Field := { name := n, ty := .int }
private def keyOf (fields : List Language.Field) (reads : Option (List String)) :
    Language.Header :=
  { functions := [({ name := "key", body := .value 5, exported := true }, none)],
    records := [⟨"Node", fields⟩], handed := [("key", "Node", reads)] }
private def task (fields : List Language.Field) : Language.Header :=
  { functions := [({ name := "finish", body := .value 6, exported := true }, none)],
    handed := [("finish", "Task", some ["value"])], promises := [⟨"Task", fields, .int⟩] }
private def twice : Language.Fn := { name := "twice", body := .times 2 }
private def same : Language.Fn := { name := "same", body := .plus 0 }
private def lane (needs : Language.Cond) (asserts : List Language.Cond := []) : Language.Header :=
  { templates := [{ name := "Lane", asserts, members := [{ name := "width", needs, value := 8 }] }] }
private def span (n : Nat) : Language.Header :=
  { templates := [{ name := "Span", explicitIf := some (.atLeast n) }] }
private def issue : Language.Fn :=
  { name := "issue", result := .handle true, body := .plus 0, exported := true }
private def calls (f : String) (constant : Bool) : List Language.Use := [.call f 3 constant]

private def newerRules : List Witness := [
  newer "second_shared_empty_member" (keyOf [sharing "a", number "key"] (some ["key"]))
    (keyOf [sharing "a", sharing "b", number "key"] (some ["key"])) (calls "key" false),
  newer "trailing_empty_member_shares"
    (keyOf [number "key", { sharing "a" with shares := false }] none)
    (keyOf [number "key", sharing "a"] none) (calls "key" false),
  newer "promise_member_appended" (task [number "value"])
    (task [number "value", { name := "owner", ty := .text }])
    [.coReturn "Task" .int, .call "finish" 0 false],
  newer "consteval_with_constant_arguments" (inHeader twice)
    (inHeader { twice with mode := .immediate }) (calls "twice" true),
  newer "consteval_address_taken" (inHeader twice)
    (inHeader { twice with mode := .immediate }) [.address "twice" 3],
  newer "function_object_only_called" (inHeader same)
    (inHeader { same with callable := true }) (calls "same" false),
  newer "member_constraint_that_holds" (lane .always) (lane (.atLeast 4))
    [.member "Lane" .int "width"],
  newer "failed_member_constraint_unused" (lane .always) (lane (.atLeast 4))
    [.instance "Lane" .char],
  newer "assertion_that_holds" (lane .always) (lane .always [.atLeast 4])
    [.instance "Lane" .int],
  newer "explicit_condition_still_false" (span 9) (span 5) [.convert "Span" .int],
  newer "copy_enabled_beside_a_move" (inHeader issue) (inHeader issue) (calls "issue" false)]

end Newer

def all : List Witness :=
  padding ++ copied ++ virtualBases ++ definitions ++ parts ++ overloads ++ members ++ conversions ++ versions ++ templates ++
  newerRules

/-- Every old side is a client that builds, links and runs. -/
theorem old_sides_valid : all.all (·.valid) = true := by decide +kernel

end AbiLean.ApiBasis.Witnesses
