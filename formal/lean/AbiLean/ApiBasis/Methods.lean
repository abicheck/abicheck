import AbiLean.ApiBasis.Function

/-!
# Member functions

One edit per class of `method`, on the declarations
`abiforge/model/api_basis/methods.py` compiles. The operators of other seeds
that generate a class are listed with their own declarations.
-/
namespace AbiLean.ApiBasis.Methods

private def m (c n : String) (ps : List Ty) (v : Int) : Fn :=
  { scope := [c], name := n, params := ps, member := true, value := v }

private def int (lvalue := false) : Arg := { ty := .int, lvalue }
private def text : Arg := { ty := .ptr (.const .char) }

private def call (c n : String) (args : List Arg) (o : Object := {}) : Use :=
  .call [c] n args (some o)

private def get := m "MeCalc" "get" [.int] 10
private def put := { m "MeCalc" "put" [.int, .int] 20 with defaults := [5] }
private def mix := m "MeCalc" "mix" [.int] 30
private def mixText := m "MeCalc" "mix" [.ptr (.const .char)] 40
private def inl := { m "MeInl" "twice" [.int] 50 with placement := .client }
private def tmpl := { m "MeTmp" "same" [.int] 60 with placement := .client, isTemplate := true }

private def one (cls edit : String) (old : Fn) (new : List Fn) (uses : List Use) : FnEdit :=
  { cls := "method/" ++ cls, edit, old := [old], new, uses }

private def useGet := [call "MeCalc" "get" [int]]

def edits : List FnEdit := [
  one "method_added" "method_added_beside" get [get, m "MeCalc" "extra" [.int] 1] useGet,
  one "method_removed" "method_dropped" get [] useGet,
  one "method_renamed" "method_renamed_plain" get [{ get with name := "fetch" }] useGet,
  one "nonpublic_method_added" "method_private_added" get
    [get, { m "MeCalc" "hidden" [.int] 1 with access := .priv }] useGet,
  { cls := "method/nonpublic_method_removed", edit := "method_private_dropped"
    old := [m "MePriv" "open" [.int] 5, { m "MePriv" "hidden" [.int] 5 with access := .priv }]
    new := [m "MePriv" "open" [.int] 5]
    uses := [call "MePriv" "open" [int]] },
  one "overload_added" "method_overload_added" get
    [get, m "MeCalc" "get" [.int, .int] 11] useGet,
  one "overload_added" "deleted_overload_added" get
    [get, { m "MeCalc" "get" [.char] 0 with placement := .deleted }]
    [call "MeCalc" "get" [{ ty := .char }]],
  { cls := "method/overload_removed", edit := "method_overload_dropped"
    old := [mix, mixText], new := [mix]
    uses := [call "MeCalc" "mix" [int], call "MeCalc" "mix" [text]] },
  one "param_added" "method_param_added" get [{ get with params := [.int, .int] }] useGet,
  one "param_added_defaulted" "method_param_added_defaulted" get
    [{ get with params := [.int, .int], defaults := [0] }] useGet,
  one "param_removed" "method_param_removed" get [{ get with params := [] }] useGet,
  one "param_retyped" "method_param_retyped" get [{ get with params := [.long] }] useGet,
  one "param_reference_change" "method_param_to_reference" get
    [{ get with params := [.ref (.const .int)] }] useGet,
  one "param_pointee_cv" "method_param_pointee_const" (m "MeCalc" "sum" [.ptr .int] 3)
    [m "MeCalc" "sum" [.ptr (.const .int)] 3] [call "MeCalc" "sum" [{ ty := .ptr .int }]],
  one "param_renamed" "method_param_renamed" { get with paramNames := ["v"] }
    [{ get with paramNames := ["value"] }] useGet,
  one "default_argument_added" "method_default_added" get [{ get with defaults := [1] }] useGet,
  one "default_argument_removed" "method_default_removed" put [{ put with defaults := [] }]
    [call "MeCalc" "put" [int]],
  one "default_argument_changed" "method_default_changed" put [{ put with defaults := [6] }]
    [call "MeCalc" "put" [int]],
  one "return_retyped" "method_return_retyped" get [{ get with ret := .double }] useGet,
  one "return_cv_ref_change" "method_return_to_reference" get
    [{ get with ret := .ref (.const .int) }] useGet,
  one "const_added" "method_const_added" get [{ get with constQual := true }] useGet,
  one "const_removed" "method_const_removed" { get with constQual := true } [get]
    [call "MeCalc" "get" [int] { isConst := true }],
  one "ref_qualifier_change" "method_ref_qualified" get [{ get with refQual := .lvalue }] useGet,
  one "static_added" "method_became_static" get [{ get with member := false }] useGet,
  one "static_removed" "method_lost_static" { get with member := false } [get]
    [.call ["MeCalc"] "get" [int]],
  one "access_narrowed" "method_access_narrowed" get [{ get with access := .priv }] useGet,
  -- An old source cannot name the method: it makes an object of the class.
  { cls := "method/access_widened", edit := "private_method_made_public"
    old := [m "NmMa" "NmMa" [] 1, { m "NmMa" "tune" [.int] 0 with access := .priv }]
    new := [m "NmMa" "NmMa" [] 1, m "NmMa" "tune" [.int] 0]
    uses := [call "NmMa" "NmMa" []] },
  one "noexcept_added" "method_noexcept_gained" get [{ get with isNoexcept := true }] useGet,
  one "noexcept_removed" "member_noexcept_removed" { get with isNoexcept := true } [get]
    [call "MeCalc" "get" [int], .noexceptOf ["MeCalc"] "get" [int] (some {})],
  one "became_inline" "method_became_inline" get [{ get with placement := .client }] useGet,
  one "became_out_of_line" "method_became_out_of_line" inl [{ inl with placement := .library }]
    [call "MeInl" "twice" [int]],
  one "became_template" "method_became_template" get
    [{ get with isTemplate := true, placement := .client }] useGet,
  one "lost_template" "method_lost_template" tmpl
    [{ tmpl with isTemplate := false, placement := .library }] [call "MeTmp" "same" [int]],
  one "deleted" "method_deleted" get [{ get with placement := .deleted }] useGet,
  { one "declaration_text_only" "method_type_respelled" get
      [{ get with params := [.named "Num"], ret := .named "Num" }] useGet with
    typedefs := [("Num", .int)] },
  one "constexpr_change" "method_constexpr_removed" { inl with isConstexpr := true } [inl]
    [.call ["MeInl"] "twice" [int] (some {}) (constant := true)]
]

def rows : List Row := edits.map FnEdit.row

/-- Every old source compiles, links and runs against the old release. -/
theorem old_side_valid : edits.all FnEdit.wellFormed = true := by decide +kernel

end AbiLean.ApiBasis.Methods
