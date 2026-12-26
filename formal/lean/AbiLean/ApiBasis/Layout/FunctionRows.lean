import AbiLean.ApiBasis.Layout.Export

/-!
# The `function` rows

The first group is `abiforge/model/api_basis/layout_functions.py`; the second
names operators of older seeds whose pinned client calls the function. Both
call one function, so a row is its two declarations and the call.
-/
namespace AbiLean.ApiBasis.Export
open Ty

def cxx (name : String) (params : List Ty) (ret : Ty := .int) : Func :=
  { decl := { name, params, ret } }
/-- A function of a C header. -/
def cfn (name : String) (params : List Ty) (ret : Ty := .int) : Func :=
  { cxx name params ret with cLinkage := true }

def call (name : String) (args : List Ty) (to : Ty := .int) : ApiBasis.Use :=
  .call [] name (args.map fun t => { ty := t }) none false to

def edit (cls name : String) (old new : Header) (uses : List ApiBasis.Use) : Edit iface :=
  { cls := "function/" ++ cls, edit := name, old, new, uses }

/-- An edit of the one function the client calls. -/
def one (cls name : String) (f g : Func) (args : List Ty) (to : Ty := .int) : Edit iface :=
  edit cls name [f] [g] [call f.decl.name args to]

def constInt : Ty := .ptr (.const .int)

def scale : Func := cxx "scale" [.int]
def ofScale (cls name : String) (g : Func) : Edit iface := one cls name scale g [.int]
def total : Func := cxx "total" [constInt, .int]
def clear : Func := cfn "clear" [.ptr .char, .int]
def retry (defaults : List Int) : Func :=
  { decl := { name := "retry", params := [.int, .int], defaults } }

def own : List (Edit iface) := [
  ofScale "param_retyped" "called_parameter_retyped" (cxx "scale" [.double]),
  one "param_pointer_level" "called_parameter_pointer_level_changed" total
    (cxx "total" [.ptr (.const constInt), .int]) [.ptr .int, .int],
  one "param_pointee_cv" "called_parameter_pointee_const_added" (cxx "length" [.ptr .char])
    (cxx "length" [.ptr (.const .char)]) [.ptr .char],
  ofScale "param_qualifier_change" "called_parameter_became_const" (cxx "scale" [.const .int]),
  one "params_reordered" "called_parameters_reordered" clear
    (cfn "clear" [.int, .ptr .char]) [.ptr .char, .int],
  one "default_argument_changed" "used_default_argument_changed" (retry [5]) (retry [6]) [.int],
  one "default_argument_changed" "used_default_argument_removed" (retry [5]) (retry []) [.int],
  one "return_retyped" "called_return_retyped" (cxx "half" [.int])
    (cxx "half" [.int] .double) [.int],
  one "return_pointer_level" "called_return_pointer_level_changed" (cxx "table" [] constInt)
    (cxx "table" [] (.ptr (.const constInt))) [] constInt,
  one "return_pointee_cv" "called_return_pointee_const_added" (cxx "name" [] (.ptr .char))
    (cxx "name" [] (.ptr (.const .char))) [] (.ptr .char),
  one "return_pointee_cv" "called_return_pointee_const_removed"
    (cxx "title" [] (.ptr (.const .char))) (cxx "title" [] (.ptr .char)) [] (.ptr (.const .char)),
  one "variadic_change" "called_function_became_variadic"
    (cxx "log" [.ptr (.const .char), .int])
    { cxx "log" [.ptr (.const .char)] with variadic := true } [.ptr (.const .char), .int],
  ofScale "exception_spec_change" "called_function_became_noexcept"
    { scale with decl := { scale.decl with isNoexcept := true } },
  ofScale "language_linkage_change" "called_function_became_extern_c" (cfn "scale" [.int]),
  one "became_out_of_line" "called_inline_function_outlined"
    { decl := { name := "twice", params := [.int], placement := .client } }
    (cxx "twice" [.int]) [.int],
  ofScale "export_declaration_mismatch" "called_function_lost_definition"
    { scale with exported := false },
  ofScale "function_renamed" "called_function_renamed" (cxx "rescale" [.int])]

def add : Func := cfn "add_ints" [.int, .int]
/-- The edit is a comment behind this declaration. -/
def scaled : Func := cfn "scale" [.named "point", .double] .double
def count : Func := cfn "get_count" []
def get : Func := { cfn "vget" [.int] with nodes := ["LIBEDIT_1.0"] }
def wget : Func := { get with decl := { get.decl with name := "wget" } }
def helper : Func := { get with decl := { get.decl with name := "edit_internal_helper" } }
def put : Func := { cfn "put" [.ptr .char] with nodes := ["LIBEDIT_1.0"] }
def ofGet (cls name : String) (g : Func) : Edit iface := one cls name get g [.int]
def ofAdd (cls name : String) (g : Func) : Edit iface := one cls name add g [.int, .int]

def older : List (Edit iface) := [
  ofAdd "param_added" "func_param_append" (cfn "add_ints" [.int, .int, .int]),
  ofAdd "param_removed" "func_param_remove" (cfn "add_ints" [.int]),
  ofAdd "param_renamed" "param_rename_header_only"
    { add with decl := { add.decl with paramNames := ["x", "y"] } },
  one "declaration_text_only" "comment_only" scaled scaled [.named "point", .double] .double,
  edit "function_added" "func_add" [count] [count, cfn "add3" [.int]] [call "get_count" []],
  edit "function_removed" "func_remove" [count] [] [call "get_count" []],
  edit "overload_added" "overload_added" [cxx "pick" [.int]]
    [cxx "pick" [.int], cxx "pick" [.double]] [call "pick" [.int]],
  one "became_inline" "func_out_of_line_to_inline" (cxx "twice" [.int])
    { decl := { name := "twice", params := [.int], placement := .client } } [.int],
  one "calling_convention_change" "func_became_ms_abi" (cfn "msf" [.int, .int])
    { cfn "msf" [.int, .int] with convention := .ms } [.int, .int],
  one "attribute_change" "func_contract_attribute_added" put { put with attributes := ["nonnull"] }
    [.ptr .char],
  ofGet "body_change" "imported_symbol_added" { get with imports := ["getenv"] },
  ofGet "binding_change" "func_became_weak" { get with weak := true },
  one "symbol_type_change" "func_became_ifunc" wget { wget with ifunc := true } [.int],
  one "visibility_change" "internal_helper_hidden" helper { helper with exported := false } [.int],
  one "version_change" "symbol_moved_version_node_keeping_alias" wget
    { wget with nodes := ["LIBEDIT_1.1", "LIBEDIT_1.0"] } [.int]]

def edits : List (Edit iface) := own ++ older

end AbiLean.ApiBasis.Export
