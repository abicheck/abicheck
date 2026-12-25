import AbiLean.ApiBasis.HeaderText

/-!
# Constants, exported objects and header-only functions

The edits of `abiforge/model/api_basis/constants.py`, and the operators of
other seeds that generate a class of the family. An operator that needs more
than its seed's own client uses the smallest declarations of its class.
-/
namespace AbiLean.ApiBasis.Constants

open HeaderText

private def num (v : Int) : Expr := .lit (.int v)
private def nth (vs : List Value) (i : Nat) : Int :=
  match vs[i]? with
  | some (.int v) => v
  | some (.dbl h) => h
  | _ => 0

private def text (cls edit : String) (old new : Release) (uses : List Use) : TextEdit :=
  ⟨cls, edit, old, new, uses⟩

/-! ## Macros -/

private def fill : Function := ⟨"cn_fill", 2, fun vs => nth vs 1⟩
private def items (body : Expr) (params : Option (List String) := none) : Macro :=
  ⟨"CN_MAX_ITEMS", params, body⟩
private def capacity (ms : List Macro) (cs : List Constant := []) : Release :=
  { macros := ms, constants := cs, functions := [fill] }
/-- `int a[CN_MAX_ITEMS]; cn_fill(a, CN_MAX_ITEMS)`, the array left out. -/
private def useCapacity : List Use :=
  [.bound (.name "CN_MAX_ITEMS"), .value (.call "cn_fill" [num 0, .name "CN_MAX_ITEMS"])]

private def capacityEdit (cls edit : String) (new : Release) : TextEdit :=
  text ("header_constant/" ++ cls) edit (capacity [items (num 16)]) new useCapacity

private def flag (shift : Int) : Release :=
  { macros := [⟨"CN_FLAG_SHIFT", none, num shift⟩,
      ⟨"CN_FLAG_SYNC", none, .op .shl (.lit (.unsigned 1)) (.name "CN_FLAG_SHIFT")⟩] }

private def host (ms : List Macro) : Release :=
  { macros := ms
    functions := [⟨"cn_resolve", 1, fun vs => if vs = [.str "localhost"] then 1 else 2⟩] }
private def useHost : List Use := [.value (.call "cn_resolve" [.name "CN_DEFAULT_HOST"])]
private def localhost : Release := host [⟨"CN_DEFAULT_HOST", none, .lit (.str "localhost")⟩]

private def ratio (h : Int) : Release :=
  { macros := [⟨"CN_RATIO", none, .lit (.dbl h)⟩]
    functions := [⟨"cn_grow", 1, fun vs => nth vs 0⟩] }

private def threshold (v : Value) : Release :=
  { macros := [⟨"CN_THRESHOLD", none, .lit v⟩], functions := [⟨"cn_level", 0, fun _ => -1⟩] }

private def release (minor : Int) : Release :=
  { macros := [⟨"CN_VERSION_MAJOR", none, num 2⟩, ⟨"CN_VERSION_MINOR", none, num minor⟩,
      ⟨"CN_VERSION_PATCH", none, num 0⟩]
    functions := [⟨"cn_minor", 0, fun _ => 9⟩] }

private def format (version : Int) : Release :=
  { macros := [⟨"CN_CONFIG_VERSION", none, num version⟩]
    functions := [⟨"cn_load", 1, fun vs => nth vs 0 * 10⟩] }

private def span (body : Expr) : Release := { macros := [⟨"CN_SPAN", none, body⟩] }
private def eightAndFour : Expr := .op .add (num 8) (num 4)
/-- `CN_SPAN * 2`. -/
private def useSpan : List Use := [.value (.op .mul (.name "CN_SPAN") (num 2))]

private def stride (step : Int) : Release :=
  { macros := [⟨"_CN_STEP", none, num step⟩,
      ⟨"CN_STRIDE", none, .op .mul (.name "_CN_STEP") (num 2)⟩] }

private def scaleBy (k : Int) : Macro :=
  ⟨"CN_SCALE", some ["v"], .op .mul (.name "v") (num k)⟩
private def scaleEdit (cls edit : String) (new : List Macro) : TextEdit :=
  text ("header_constant/" ++ cls) edit { macros := [scaleBy 2] } { macros := new }
    [.value (.call "CN_SCALE" [num 3])]

private def openWith (mode : Int) : Release :=
  { macros := [⟨"cn_open", some ["id"], .call "cn_open_mode" [.name "id", num mode]⟩]
    functions := [⟨"cn_open_mode", 2, fun vs => nth vs 0 * 10 + nth vs 1⟩] }

private def connect : Function := ⟨"cn_connect", 1, fun vs => nth vs 0⟩

def macroEdits : List TextEdit := [
  capacityEdit "macro_value_changed" "macro_capacity_raised" (capacity [items (num 32)]),
  text "header_constant/macro_value_changed" "macro_flag_moved" (flag 4) (flag 5)
    [.value (.name "CN_FLAG_SYNC")],
  text "header_constant/macro_value_changed" "macro_string_changed" localhost
    (host [⟨"CN_DEFAULT_HOST", none, .lit (.str "127.0.0.1")⟩]) useHost,
  text "header_constant/macro_value_changed" "macro_ratio_changed" (ratio 150) (ratio 125)
    [.value (.call "cn_grow" [.name "CN_RATIO"])],
  text "header_constant/macro_value_changed" "macro_release_bumped" (release 4) (release 5)
    [.value (.op .atLeast (.call "cn_minor" []) (.name "CN_VERSION_MINOR"))],
  text "header_constant/macro_value_changed" "macro_format_version_raised" (format 1) (format 2)
    [.value (.call "cn_load" [.name "CN_CONFIG_VERSION"])],
  text "header_constant/macro_value_changed" "macro_changed_through_reserved" (stride 4) (stride 5)
    [.value (.name "CN_STRIDE")],
  text "header_constant/macro_value_changed" "header_constant_changed"
    { constants := [⟨"EDIT_LIMIT", .int 16, true⟩] }
    { constants := [⟨"EDIT_LIMIT", .int 32, true⟩] } [.value (.name "EDIT_LIMIT")],
  capacityEdit "macro_added" "macro_added_beside"
    (capacity [items (num 16), ⟨"CN_MIN_ITEMS", none, num 2⟩]),
  capacityEdit "macro_removed" "macro_dropped" (capacity []),
  text "header_constant/macro_removed" "macro_string_dropped" localhost (host []) useHost,
  text "header_constant/macro_type_changed" "macro_became_unsigned"
    (threshold (.int 100)) (threshold (.unsigned 100))
    [.value (.op .less (.call "cn_level" []) (.name "CN_THRESHOLD"))],
  capacityEdit "macro_respelled" "macro_written_as_expression"
    (capacity [items (.op .mul (num 4) (num 4))]),
  text "header_constant/macro_respelled" "macro_lost_parentheses" (span eightAndFour)
    (span (.bare eightAndFour)) useSpan,
  capacityEdit "macro_became_constant" "macro_became_enumerator"
    (capacity [] [⟨"CN_MAX_ITEMS", .int 16, true⟩]),
  scaleEdit "function_macro_added" "function_macro_added_beside"
    [scaleBy 2, ⟨"CN_HALVE", some ["v"], .name "v"⟩],
  scaleEdit "function_macro_removed" "function_macro_dropped" [],
  scaleEdit "function_macro_body_changed" "function_macro_factor_changed" [scaleBy 3],
  text "header_constant/function_macro_body_changed" "function_macro_argument_changed"
    (openWith 1) (openWith 2) [.value (.call "cn_open" [num 7])],
  scaleEdit "function_macro_params_changed" "function_macro_param_added"
    [⟨"CN_SCALE", some ["v", "by"], .op .mul (.name "v") (.name "by")⟩],
  capacityEdit "macro_form_changed" "macro_became_function_like"
    (capacity [items (num 16) (some ["kind"])]),
  scaleEdit "macro_form_changed" "function_macro_became_object_like"
    [⟨"CN_SCALE", none, num 2⟩],
  text "header_constant/macro_became_function" "function_macro_became_function"
    { macros := [⟨"cn_square", some ["v"], .op .mul (.name "v") (.name "v")⟩] }
    { functions := [⟨"cn_square", 1, fun vs => nth vs 0 * nth vs 0⟩] }
    [.value (.call "cn_square" [num 5])],
  text "header_constant/macro_hides_declaration" "macro_redirects_function"
    { functions := [connect] }
    { macros := [⟨"cn_connect", some ["port"], .call "cn_connect_tls" [.name "port", num 1]⟩]
      functions := [connect, ⟨"cn_connect_tls", 2, fun vs => nth vs 0 + 1000 * nth vs 1⟩] }
    [.value (.call "cn_connect" [num 80])]
]

/-! ## Exported objects -/

private def one (cls edit : String) (old : Object) (new : List Object)
    (uses : List Use := [.read old.name]) : TextEdit :=
  text ("variable/" ++ cls) edit { objects := [old] } { objects := new } uses

private def g : Object := { name := "g" }

def variableEdits : List TextEdit := [
  one "variable_added" "object_added" g [g, { name := "g_more" }],
  one "variable_removed" "object_removed" g [],
  one "variable_renamed" "object_renamed_plain" g [{ g with name := "g_new", storage := "g" }],
  one "initial_value_change" "const_object_value_changed"
    { g with isConst := true, initial := 3 } [{ g with isConst := true, initial := 4 }],
  one "retyped_same_size" "object_retyped_same_size" g [{ g with ty := .float }],
  one "size_grows" "var_type_change" g [{ g with ty := .long, bytes := 8, align := 8 }],
  one "size_grows" "object_array_grew" { g with ty := .ints, bytes := 16 }
    [{ g with ty := .ints, bytes := 32 }],
  one "size_shrinks" "object_shrank" { g with ty := .long, bytes := 8, align := 8 } [g],
  one "cv_change" "object_lost_const" { g with isConst := true } [g],
  one "visibility_change" "object_hidden" g [{ g with exported := false }],
  one "tls_change" "object_became_tls" g [{ g with threadLocal := true }],
  one "binding_change" "object_became_weak" g [{ g with weak := true }],
  one "alignment_change" "object_alignment_reduced" { g with align := 16 } [{ g with align := 2 }],
  one "alignment_change" "object_alignment_raised" { g with align := 16 } [{ g with align := 64 }],
  one "version_change" "object_moved_version_node" g [{ g with version := "V2" }],
  one "became_inline" "object_became_inline_variable" g [{ g with weak := true }],
  one "export_declaration_mismatch" "source_only_var_export_added"
    { g with exported := false } [g] [],
  text "variable/shared_storage_change" "object_alias_separated"
    { objects := [{ name := "cn_level_default" },
        { name := "cn_level_now", storage := "cn_level_default", weak := true }] }
    { objects := [{ name := "cn_level_default" }, { name := "cn_level_now" }] }
    [.storeThenRead "cn_level_now" "cn_level_default" 5]
]

/-! ## Static data members -/

private def total : Object := { name := "CsTotal::total", initial := 3 }
private def bump : Function := ⟨"CsTotal::bump", 0, fun _ => 6⟩
private def totals (os : List Object) : Release := { functions := [bump], objects := os }
private def totalEdit (cls edit : String) (new : List Object) : TextEdit :=
  text ("static_member/" ++ cls) edit (totals [total]) (totals new)
    [.store "CsTotal::total", .value (.call "CsTotal::bump" []), .read "CsTotal::total"]

private def kMax (v : Int) : Constant := ⟨"CsBound::kMax", .int v, true⟩
private def bounds (cs : List Constant) : Release :=
  { constants := cs, functions := [⟨"CsBound::fill", 2, fun vs => nth vs 1⟩] }
private def boundEdit (cls edit : String) (new : List Constant) : TextEdit :=
  text ("static_member/" ++ cls) edit (bounds [kMax 8]) (bounds new)
    [.bound (.name "CsBound::kMax"),
     .value (.call "CsBound::fill" [num 0, .name "CsBound::kMax"])]

def staticMemberEdits : List TextEdit := [
  totalEdit "static_member_added" "static_member_added_beside"
    [total, { name := "CsTotal::peak", initial := 9 }],
  boundEdit "static_member_added" "static_constant_added_beside"
    [kMax 8, ⟨"CsBound::kMin", .int 1, true⟩],
  totalEdit "static_member_removed" "static_member_dropped" [],
  boundEdit "static_member_removed" "static_constant_dropped" [],
  totalEdit "static_member_retyped" "static_member_became_double"
    [{ total with ty := .double, bytes := 8, align := 8 }],
  boundEdit "static_member_value_changed" "static_constant_raised" [kMax 9],
  -- `const` with an initializer and `constexpr` give a client the same constant.
  boundEdit "static_member_became_constexpr" "static_constant_became_constexpr" [kMax 8],
  text "static_member/static_member_lost_constexpr" "static_constant_left_header"
    { constants := [⟨"CsDepth::kDepth", .int 4, true⟩] }
    { objects := [{ name := "CsDepth::kDepth", isConst := true, initial := 4 }] }
    [.bound (.op .mul (.name "CsDepth::kDepth") (num 2))],
  totalEdit "static_member_cv_change" "static_member_became_const"
    [{ total with isConst := true }],
  totalEdit "static_member_access_narrowed" "static_member_made_private"
    [{ total with isPublic := false }],
  text "static_member/static_member_access_widened" "static_member_access_widened"
    (totals [{ total with isPublic := false }]) (totals [total])
    [.value (.call "CsTotal::bump" [])]
]

/-! ## Functions defined in a header -/

private def twice (ps : List String) (x : String) (e : Expr) : Inline :=
  { name := "cs_twice", params := ps, body := .local x e (.name x) }
private def twiceBy (k : Int) (x := "out") : Inline :=
  twice ["v"] x (.op .mul (.name "v") (num k))
private def twiceEdit (cls edit : String) (new : List Inline) : TextEdit :=
  text ("inline_function/" ++ cls) edit { inlines := [twiceBy 2] } { inlines := new }
    [.value (.call "cs_twice" [num 6])]

private def net : Function := ⟨"cs_net", 1, fun vs => nth vs 0 * 3⟩
private def price (body : Expr) (fs : List Function) : Release :=
  { inlines := [⟨"cs_price", ["v"], .op .add body (num 1), false⟩], functions := fs }

private def cells (isConstexpr : Bool) : Release :=
  { inlines := [⟨"cs_cells", ["w", "h"], .op .mul (.name "w") (.name "h"), isConstexpr⟩] }

def inlineEdits : List TextEdit := [
  twiceEdit "inline_added" "static_inline_helper_added"
    [twiceBy 2, { name := "helper", params := [], body := num 1 }],
  twiceEdit "inline_removed" "header_inline_removed" [],
  twiceEdit "inline_signature_changed" "inline_param_added"
    [twice ["v", "by"] "out" (.op .mul (.name "v") (.name "by"))],
  twiceEdit "inline_body_changed" "inline_body_rescaled" [twiceBy 4],
  twiceEdit "inline_body_refactored" "inline_local_renamed" [twiceBy 2 "doubled"],
  text "inline_function/inline_calls_new_export" "inline_started_new_call"
    (price (.call "cs_net" [.name "v"]) [net])
    (price (.call "cs_net_rounded" [.name "v", num 1])
      [net, ⟨"cs_net_rounded", 2, fun vs => nth vs 0 * 3 / nth vs 1 * nth vs 1⟩])
    [.value (.call "cs_price" [num 6])],
  text "inline_function/constexpr_added" "inline_became_constexpr"
    (cells false) (cells true) [.value (.call "cs_cells" [num 6, num 7])],
  text "inline_function/constexpr_removed" "constexpr_dropped"
    (cells true) (cells false) [.bound (.call "cs_cells" [num 6, num 7])]
]

def edits : List TextEdit := macroEdits ++ variableEdits ++ staticMemberEdits ++ inlineEdits

def rows : List Row := edits.map TextEdit.row

/-- Every old source compiles, links and runs against the old release. -/
theorem old_side_valid : edits.all TextEdit.wellFormed = true := by decide +kernel

/-- A replacement list loses its parentheses: the client's 24 becomes the 16 of
`8 + 4 * 2`. A client that writes nothing beside the name sees no change. -/
theorem parentheses_are_part_of_a_macro :
    results (span eightAndFour) useSpan = [some (.value (.int 24))] ∧
      results (span (.bare eightAndFour)) useSpan = [some (.value (.int 16))] ∧
      results (span (.bare eightAndFour)) [.value (.name "CN_SPAN")] =
        results (span eightAndFour) [.value (.name "CN_SPAN")] := by decide +kernel

/-! ## Header text is in no symbol, for every release and client -/

/-- Macros, in-class constants and inline bodies are not exported. So a client
that ran keeps running, whatever a release does to them. -/
theorem header_text_keeps (r : Release) (ms : List Macro) (cs : List Constant)
    (is : List Inline) (needs : List (Import × Contract))
    (linked : oldClient needs r.exports = .keeps) :
    oldClient needs { r with macros := ms, constants := cs, inlines := is }.exports
      = .keeps := linked

private theorem expand_name (ms : List Macro) (n : Nat) (x : String) :
    expand ms (n + 1) [] (.name x) = match macroNamed ms [] x with
      | some { params := none, body, .. } => expand ms n [x] body
      | _ => some (.name x) := rfl

private theorem compile_name (r : Release) (k : Bool) (n : Nat) (x : String) :
    compile r k (n + 1) (.name x) =
      (r.constants.find? fun c => c.name = x).bind fun c =>
        if c.isPublic then some (c.value, []) else none := rfl

private theorem build_value (r : Release) (e : Expr) :
    build r (.value e) = (expand r.macros (11 + 1) [] e).bind fun e =>
      (compile r false (11 + 1) e).bind fun p => some (.value p.1, p.2) := rfl

/-- A client that names an object-like macro holds its value and no import. -/
theorem macro_value_is_compiled_in (r : Release) (x : String) (v : Value)
    (h : r.macros.find? (fun m => m.name = x) = some ⟨x, none, .lit v⟩) :
    build r (.value (.name x)) = some (.value v, []) := by
  rw [build_value, expand_name]
  simp only [macroNamed, h, List.not_mem_nil, if_false]
  rfl

theorem macro_value_change_differs (old new : Release) (x : String) (v w : Value)
    (ho : old.macros.find? (fun m => m.name = x) = some ⟨x, none, .lit v⟩)
    (hn : new.macros.find? (fun m => m.name = x) = some ⟨x, none, .lit w⟩) (ne : v ≠ w) :
    rebuilt (results old [.value (.name x)]) (results new [.value (.name x)]) = .differs := by
  simp [results, macro_value_is_compiled_in _ _ _ ho, macro_value_is_compiled_in _ _ _ hn,
    rebuilt, ne]

/-- A name the header defines in no way rejects every use of it. -/
theorem undefined_name_rejects (r : Release) (x : String)
    (m : r.macros.find? (fun m => m.name = x) = none)
    (c : r.constants.find? (fun c => c.name = x) = none) :
    build r (.value (.name x)) = none := by
  rw [build_value, expand_name]
  simp only [macroNamed, m, List.not_mem_nil, if_false, Option.some_bind]
  rw [compile_name, c]
  rfl

theorem every_length {α : Type} : ∀ (l : List (Option α)) (out : List α),
    every l = some out → out.length = l.length
  | [], out, h => by simp [every] at h; simp [← h]
  | none :: _, out, h => by simp [every] at h
  | some a :: rest, out, h => by
    simp only [every, Option.map_eq_some'] at h
    obtain ⟨tail, ht, rfl⟩ := h
    simp [every_length rest tail ht]

/-- C11 6.10.3p4 for every macro, argument list and nesting depth. -/
theorem wrong_arity_rejects (ms : List Macro) (n : Nat) (f : String) (ps : List String)
    (body : Expr) (args : List Expr)
    (h : ms.find? (fun m => m.name = f) = some ⟨f, some ps, body⟩)
    (ne : ps.length ≠ args.length) : expand ms (n + 1) [] (.call f args) = none := by
  simp only [expand, macroNamed, h, List.not_mem_nil, if_false, Option.bind_eq_bind]
  cases e : every (args.map (expand ms n [])) with
  | none => rfl
  | some out =>
    have len : out.length = args.length := by simpa using every_length _ _ e
    simp [len, ne]

/-- C11 6.10.3p10: without an argument list a function-like macro's name stays. -/
theorem function_like_name_is_not_replaced (ms : List Macro) (n : Nat) (x : String)
    (ps : List String) (body : Expr)
    (h : ms.find? (fun m => m.name = x) = some ⟨x, some ps, body⟩) :
    expand ms (n + 1) [] (.name x) = some (.name x) := by
  simp [expand, macroNamed, h]

/-- A local variable's name changes no compiled body. -/
theorem local_name_is_free (r : Release) (k : Bool) (n : Nat) (x y : String) (e : Expr) :
    compile r k n (.local x e (.name x)) = compile r k n (.local y e (.name y)) := by
  cases n with
  | zero => rfl
  | succ n => cases n <;> simp [compile, subst, Env.get]

/-! ## Objects, for every declaration -/

/-- The initial value and the binding are in no contract: what the library
exports for the object stays the same. -/
theorem runtime_facts_not_in_contract (r : Release) (o : Object) (v : Int) (w : Bool) :
    r.objectExports { o with initial := v, weak := w } = r.objectExports o := rfl

/-- A library offers a copy exactly to storage aligned as its definition is. -/
theorem copy_offered_iff (r : Release) (o : Object) (a : Nat) (c : Contract)
    (seen : o.exported = true) :
    (⟨o.name, o.version, .copy a⟩, c) ∈ r.objectExports o ↔
      a ∈ alignments ∧ o.align ≤ a ∧ c = r.contract o := by
  unfold Release.objectExports
  have rearrange : (∃ b, b ∈ alignments ∧ o.align ≤ b ∧ a = b ∧ c = r.contract o) ↔
      a ∈ alignments ∧ o.align ≤ a ∧ c = r.contract o :=
    ⟨fun ⟨_, m, le, eq, k⟩ => eq ▸ ⟨m, le, k⟩, fun ⟨m, le, k⟩ => ⟨a, m, le, rfl, k⟩⟩
  cases h : o.isConst <;> simpa [seen, and_assoc, eq_comm] using rearrange

private theorem copy_comes_from (r : Release) (q : Object) (e : Import × Contract)
    (n v : String) (a : Nat) (he : e ∈ r.objectExports q) (same : e.1 = ⟨n, v, .copy a⟩) :
    q.name = n ∧ q.align ≤ a := by
  have fits : ∀ b c, b ∈ alignments.filter (q.align ≤ ·) →
      ((⟨q.name, q.version, .copy b⟩, c) : Import × Contract) = e →
      q.name = n ∧ q.align ≤ a := by
    rintro b c hb rfl
    simp only [Import.mk.injEq, Action.copy.injEq] at same
    obtain ⟨name, _, rfl⟩ := same
    exact ⟨name, by simpa using (List.mem_filter.mp hb).2⟩
  unfold Release.objectExports at he
  split at he
  · simp only [List.cons_append, List.mem_cons, List.mem_append, List.mem_map] at he
    rcases he with rfl | ⟨b, hb, eq⟩ | he
    · simp at same
    · exact fits b _ hb eq
    · split at he
      · cases he
      · simp only [List.mem_singleton] at he
        subst he; simp at same
  · cases he

/-- So an object that needs more than the storage an old client reserved for its
copy breaks that client, whatever else the release exports. -/
theorem raised_alignment_breaks (old new : Release) (o p : Object) (a : Action)
    (only : ∀ q ∈ new.objects, q.name = o.name → q = p) (more : o.align < p.align) :
    oldClient (old.access o a) new.exports = .breaks := by
  refine missing_symbol_breaks _ _ (old.need o (.copy o.align)) (by simp [Release.access]) ?_
  unfold bind
  rw [Option.map_eq_none', List.find?_eq_none]
  intro e he same
  have same : e.1 = ⟨o.name, o.version, .copy o.align⟩ := by simpa [Release.need] using same
  simp only [Release.exports, List.mem_append, List.mem_map, List.mem_flatMap] at he
  rcases he with ⟨f, _, rfl⟩ | ⟨q, hq, he⟩
  · simp at same
  · obtain ⟨name, le⟩ := copy_comes_from new q e _ _ _ he same
    rw [only q hq name] at le
    exact absurd le (Nat.not_le.mpr more)

/-- The type, the size, thread-local storage and the names that share the
storage are. An old client that binds to other ones breaks. -/
theorem object_contract_breaks (old new : Release) (o p : Object) (a : Action)
    (binds : bind new.exports ⟨o.name, o.version, a⟩ = some (new.contract p))
    (ne : new.contract p ≠ old.contract o) :
    oldClient [old.need o a] new.exports = .breaks :=
  changed_contract_breaks _ _ (old.need o a) _ (by simp) binds ne

theorem size_in_contract (r s : Release) (o p : Object) (ne : p.bytes ≠ o.bytes) :
    s.contract p ≠ r.contract o := by
  simp [Release.contract, ne]

theorem tls_in_contract (r s : Release) (o p : Object) (ne : p.threadLocal ≠ o.threadLocal) :
    s.contract p ≠ r.contract o := by
  simp [Release.contract, ne]

/-- A constant object offers no store, and a hidden one nothing. -/
theorem const_offers_no_store (r : Release) (o : Object) (h : o.isConst = true) :
    ∀ e ∈ r.objectExports o, e.1.action ≠ .store := by
  unfold Release.objectExports
  split
  · simp only [h, if_true, List.append_nil]
    intro e he
    rcases List.mem_cons.mp he with rfl | he
    · simp
    · obtain ⟨_, _, rfl⟩ := List.mem_map.mp he
      simp
  · simp

theorem hidden_offers_nothing (r : Release) (o : Object) (h : o.exported = false) :
    r.objectExports o = [] := by simp [Release.objectExports, h]

end AbiLean.ApiBasis.Constants
