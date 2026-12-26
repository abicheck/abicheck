import AbiLean.ApiBasis.CTypesModel

/-!
# Callbacks, unions, anonymous members, opaque types and typedefs

One edit per class, on the declarations `abiforge/model/api_basis/ctypes.py`
compiles; the operators of other seeds that generate a class are listed with
their own declarations. The model is `CTypesModel`; the theorems below hold
for every declaration, and the rows are computed.
-/
namespace AbiLean.ApiBasis.CTypes

/-! ## What no client can notice in its binary -/

/-- A typedef is its target: a function whose resolved type is the same has
the same symbol and the same argument places, whatever its header calls them. -/
theorem typedef_transparent (r s : Release) (f g : Fn) (name : f.name = g.name)
    (linkage : f.clinkage = g.clinkage)
    (roles : f.params.map (·.1) = g.params.map (·.1))
    (type : r.fnType f = s.fnType g) : r.fnFacts f = s.fnFacts g := by
  have void (ps : List (String × DTy)) :
      ps.map (fun p => (p.1, CTy.void)) = (ps.map (·.1)).map (·, CTy.void) := by simp
  unfold Release.fnFacts
  rw [type, name, linkage, void, void, roles]

/-- C++: once every overload of `n` in the new library takes other types than
the client passed, its symbol is gone, whatever the headers call the types. -/
theorem remangled_breaks (needs : List (Key × Fact)) (new : Library Key Fact)
    (n : String) (ps : List DTy) (used : (.sym n (some ps), .symbol) ∈ needs)
    (others : ∀ e ∈ new, e.1 ≠ .sym n (some ps)) : oldClient needs new = .breaks := by
  refine missing_symbol_breaks needs new _ used ?_
  have none : new.find? (fun e => decide (e.1 = Key.sym n (some ps))) = none :=
    List.find?_eq_none.mpr fun e he => by simpa using others e he
  simp [bind, none]

theorem noexcept_moves_nothing (f : FnTy) (b : Bool) (args : List (String × CTy)) :
    { f with noexcept := b }.places args = f.places args := rfl

/-- Const behind a pointer is a promise, not a place. -/
theorem pointee_const_same_kind (t : CTy) :
    (CTy.ptr (.const t)).kind = (CTy.ptr t).kind := rfl

/-- Neither the tag of a record nor `void` is in the kind of a pointer. -/
theorem handles_same_kind (a b : String) :
    (CTy.ptr (.record a)).kind = (CTy.ptr (.record b)).kind ∧
    (CTy.ptr (.record a)).kind = (CTy.ptr .void).kind := ⟨rfl, rfl⟩

/-! ## What moves a callback's arguments -/

/-- SysV: an integer argument added in front moves the next integer one. -/
theorem inserted_argument_moves_next (gp sse : Nat) (k l : Kind) (ks : List Kind)
    (hk : k.isSse = false) (hl : l.isSse = false) :
    (placeFrom false gp sse (l :: ks)).head? = some ⟨false, false, gp, l⟩ ∧
    (placeFrom false gp sse (k :: l :: ks))[1]? = some ⟨false, false, gp + 1, l⟩ := by
  simp [placeFrom, hk, hl]

/-- And one added in the other register class does not. -/
theorem other_class_moves_nothing (gp sse : Nat) (k : Kind) (ks : List Kind)
    (hk : k.isSse = true) (ints : ∀ l ∈ ks, l.isSse = false) :
    (placeFrom false gp sse (k :: ks)).tail = placeFrom false gp sse ks := by
  have shift (ks : List Kind) (ints : ∀ l ∈ ks, l.isSse = false) (g a b : Nat) :
      placeFrom false g a ks = placeFrom false g b ks := by
    induction ks generalizing g with
    | nil => rfl
    | cons l ls ih =>
      have hl := ints l (List.mem_cons_self _ _)
      simp only [placeFrom, hl, Bool.false_eq_true, if_false, List.cons.injEq, true_and]
      exact ih (fun m hm => ints m (List.mem_cons_of_mem _ hm)) _
  simp only [placeFrom, hk, Bool.false_eq_true, if_false, if_true, List.tail_cons]
  exact shift ks ints _ _ _

/-- The values of an integer type: bits, signed (`char` as x86-64 has it). -/
def CTy.values : CTy → Option (Nat × Bool)
  | .char => some (8, true)
  | .short => some (16, true)
  | .ushort => some (16, false)
  | .int => some (32, true)
  | .uint => some (32, false)
  | .long => some (64, true)
  | _ => none

/-- Every value of the type is one of `int`: all bits but a sign fit in 31. -/
def fitsInt (v : Nat × Bool) : Bool := (if v.2 then v.1 - 1 else v.1) ≤ 31

/-- **6.3.1.1p2: an argument in the ellipsis arrives as `int` when `int` holds
all values of its integer type, as `double` when it is a float, and as itself
otherwise**, for every type without a qualifier. -/
theorem ellipsis_promotion (t : CTy) (plain : t.isConst = false) :
    t.promoted = if t.values.any fitsInt then .int
      else if t = .float then .double else t := by
  cases t <;> simp_all [CTy.promoted, CTy.values, fitsInt, CTy.isConst]

/-- And a promoted type is not promoted again. -/
theorem promotion_is_final (t : CTy) : t.promoted.promoted = t.promoted := by
  induction t <;> simp_all [CTy.promoted]

theorem promoted_float_changes_kind : CTy.float.promoted.kind ≠ CTy.float.kind := by
  decide

theorem convention_changes_every_call (f : FnTy) (args : List (String × CTy)) :
    { f with ms := !f.ms }.places args ≠ f.places args := by
  intro h
  have := congrArg List.getLast? h
  simp [FnTy.places] at this

/-! ## Unions: every alternative starts where the union does -/

/-- A name for an anonymous member renames paths and moves nothing. -/
theorem naming_moves_nothing (packed : Bool) (start : Nat) (a b : Option String)
    (alts : List (List Field)) :
    ((Member.overlay a alts).slots packed start).map (fun s => (s.offset, s.type)) =
      ((Member.overlay b alts).slots packed start).map fun s => (s.offset, s.type) := by
  simp [Member.slots, run, List.map_flatten, Function.comp_def]

theorem naming_same_box (packed : Bool) (a b : Option String) (alts : List (List Field)) :
    (Member.overlay a alts).box packed = (Member.overlay b alts).box packed := rfl

theorem alternative_added_keeps_slots (packed : Bool) (start : Nat) (n : Option String)
    (alts : List (List Field)) (alt : List Field) :
    (Member.overlay n (alts ++ [alt])).slots packed start =
      (Member.overlay n alts).slots packed start ++ run packed start n.toList alt := by
  simp [Member.slots]

/-- An alternative that is no longer and no stricter leaves size and alignment. -/
theorem absorbed_alternative (alts : List (List Layout.FType)) (alt : List Layout.FType)
    (short : Layout.endFrom 0 alt ≤ overlayEnd alts)
    (loose : Layout.maxAlign alt ≤ overlayAlign alts) :
    overlayBox (alts ++ [alt]) = overlayBox alts := by
  have e : overlayEnd (alts ++ [alt]) = overlayEnd alts := by
    simp only [overlayEnd, List.foldl_append, List.foldl_cons, List.foldl_nil]
    exact Nat.max_eq_left short
  have a : overlayAlign (alts ++ [alt]) = overlayAlign alts := by
    simp only [overlayAlign, List.foldl_append, List.foldl_cons, List.foldl_nil]
    exact Nat.max_eq_left loose
  simp only [overlayBox, e, a]

/-- One that is longer than the whole union grows it. -/
theorem longer_alternative_grows (alts : List (List Layout.FType))
    (alt : List Layout.FType) (long : (overlayBox alts).size < Layout.endFrom 0 alt) :
    (overlayBox alts).size < (overlayBox (alts ++ [alt])).size := by
  have pos : 0 < overlayAlign (alts ++ [alt]) := by
    have ge (as : List (List Layout.FType)) (m : Nat) (h : 0 < m) :
        0 < as.foldl (fun m a => max m (Layout.maxAlign a)) m := by
      induction as generalizing m with
      | nil => exact h
      | cons x xs ih =>
        exact ih _ (Nat.lt_of_lt_of_le h (Nat.le_max_left _ _))
    exact ge _ 1 (by decide)
  have e : Layout.endFrom 0 alt ≤ overlayEnd (alts ++ [alt]) := by
    simp only [overlayEnd, List.foldl_append, List.foldl_cons, List.foldl_nil]
    exact Nat.le_max_right _ _
  exact Nat.lt_of_lt_of_le long (Nat.le_trans e (Layout.le_alignUp _ _ pos))

/-! ## Ops tables: a slot is a pointer-sized field -/

private def slotBox (n : String) : Layout.FType := ⟨n, 8, 8⟩

/-- A function pointer appended to a table grows it, whatever it holds. -/
theorem appended_slot_grows (fields : List Layout.FType) (n : String)
    (aligned : Layout.maxAlign fields ≤ 8) :
    Layout.sizeOf fields < Layout.sizeOf (Layout.append (slotBox n) fields) :=
  Layout.append_grows_size fields (slotBox n) (Nat.succ_pos 7) aligned

/-- One inserted before a slot moves that slot. -/
theorem inserted_slot_moves_next (start : Nat) (n next : String) (rest : List Layout.FType) :
    ∃ a b, (Layout.offsetsFrom start (slotBox next :: rest)).head? = some a ∧
      (Layout.offsetsFrom start (slotBox n :: slotBox next :: rest))[1]? = some b ∧ a < b :=
  ⟨_, _, Layout.insert_moves_next start (slotBox n) (slotBox next) rest
    (Nat.succ_pos 7) (Nat.succ_pos 7) (Nat.le_refl 8)⟩

/-- A field given another type of the same size and alignment moves nothing:
a reserved pointer that becomes a slot. -/
theorem same_box_same_layout (packed : Bool) (before after : List Member) (f g : Field)
    (box : ∀ n, Field.box packed { f with name := n } = Field.box packed { g with name := n }) :
    (Layout.offsets ((before ++ .field f :: after).map fun m => { m.box packed with name := "" }))
      = Layout.offsets
        ((before ++ .field g :: after).map fun m => { m.box packed with name := "" }) := by
  have h := congrArg (fun b : Layout.FType => { b with name := "" }) (box "")
  have hf : { f.box packed with name := "" } = { g.box packed with name := "" } := by
    simpa [Field.box] using h
  simp only [List.map_append, List.map_cons, Member.box, hf]

/-! ## The declarations -/

private def fnptr (f : FnTy) : DTy := .code f
private def text : CTy := .ptr (.const .char)
private def a (n : String) : DTy := .data (.alias n)
private def one (tag : String) : CTy := .ptr (.const (.record tag))

/-- A function that takes data and one callback, given by typedef `cb`. -/
private def taking (api cb : String) (params : List (String × DTy)) : Fn :=
  { name := api, params := params ++ [("fn", a cb)] }

private def callbacks (cb : String) (type : FnTy) (fn : Fn)
    (args : List (String × CTy)) : Release :=
  { aliases := [(cb, type)], fns := [fn], callbacks := [⟨fn.name, args⟩] }

private def callback (cls edit : String) (cb : String) (old new : FnTy) (fn : Fn)
    (given : List DTy) (args later : List (String × CTy)) : Edit :=
  { cls := "callback/" ++ cls, edit
    old := callbacks cb old fn args, new := callbacks cb new fn later
    -- The client passes a function of the old type.
    uses := [.call fn.name (given ++ [fnptr old])] }

private def eachFn := taking "ct_each" "ct_each_fn"
  [("v", .data (.ptr (.const .int))), ("n", .data .int)]
private def mapFn := taking "ct_map" "ct_map_fn"
  [("v", .data (.ptr (.const .int))), ("n", .data .int)]
private def value : String × CTy := ("value", .int)
private def index : String × CTy := ("index", .int)
private def user : String × CTy := ("user", .ptr .void)
private def ints : List DTy := [.data (.ptr .int), .data .int]

private def callbackEdits : List Edit := [
  callback "callback_param_added" "callback_index_param_inserted" "ct_each_fn"
    ⟨[.int, .ptr .void], .int, false, false, false⟩
    ⟨[.int, .int, .ptr .void], .int, false, false, false⟩
    eachFn ints [value, user] [index, value, user],
  callback "callback_param_removed" "callback_index_param_dropped" "ct_map_fn"
    { params := [.int, .int] } { params := [.int] } mapFn ints [index, value] [value],
  callback "callback_param_retyped" "callback_params_became_double" "ct_copy_fn"
    { params := [.int, .int] } { params := [.double, .double] }
    (taking "ct_copy" "ct_copy_fn" [("total", .data .int)]) [.data .int]
    [("done", .int), ("total", .int)] [("done", .int), ("total", .int)],
  callback "callback_param_pointee_cv" "callback_param_pointee_became_const" "ct_log_fn"
    { params := [.ptr .char] } { params := [text] }
    (taking "ct_log" "ct_log_fn" [("code", .data .int)]) [.data .int]
    [("line", .ptr .char)] [("line", .ptr .char)],
  callback "callback_return_changed" "callback_result_became_double" "ct_score_fn"
    { params := [.int] } { params := [.int], ret := .double }
    (taking "ct_score" "ct_score_fn" [("n", .data .int)]) [.data .int] [value] [value],
  callback "callback_variadic_change" "callback_became_variadic" "ct_trace_fn"
    { params := [text, .float] } { params := [text], ellipsis := true }
    (taking "ct_trace" "ct_trace_fn" [("v", .data .float)]) [.data .float]
    [("name", text), ("value", .float)] [("name", text), ("value", .float)],
  callback "callback_convention_change" "callback_became_ms_abi" "ct_order_fn"
    { params := [.int, .int] } { params := [.int, .int], ms := true }
    (taking "ct_order" "ct_order_fn" [("a", .data .int), ("b", .data .int)])
    [.data .int, .data .int] [("a", .int), ("b", .int)] [("a", .int), ("b", .int)]]

private def ints1 : FnTy := { params := [.int] }

/-! `noexcept` is in the mangled name of a C++ function and in no C name. -/
private def waiting (api cb : String) (clinkage noexc : Bool) : Release :=
  callbacks cb { ints1 with noexcept := noexc }
    { taking api cb [("v", .data .int)] with clinkage } [value]

private def noexceptEdits : List Edit :=
  [("callback_became_noexcept", "ct_wait", "CtWaitFn", false),
   ("c_callback_became_noexcept", "ct_at_exit", "CtExitFn", true)].map
    fun (edit, api, cb, clinkage) =>
      { cls := "callback/callback_noexcept_change", edit
        old := waiting api cb clinkage false, new := waiting api cb clinkage true
        uses := [.call api [.data .int, fnptr ints1]] }

private def done : Release :=
  callbacks "ct_done_fn" ints1 (taking "ct_finish" "ct_done_fn" [("v", .data .int)])
    [("status", .int)]
private def hook : Release :=
  callbacks "ct_hook_fn" ints1 (taking "ct_hook" "ct_hook_fn" [("v", .data .int)]) [value]

private def callbackTypedefEdits : List Edit := [
  { cls := "callback/callback_typedef_added", edit := "callback_typedef_added_beside"
    old := done
    new := { done with aliases := done.aliases ++ [("ct_abort_fn", .code ⟨[.int], .void, false, false, false⟩)] }
    uses := [.call "ct_finish" [.data .int, fnptr ints1]] },
  { cls := "callback/callback_typedef_removed", edit := "callback_typedef_dropped"
    old := hook
    new := { hook with
      aliases := []
      fns := [{ name := "ct_hook", params := [("v", .data .int), ("fn", fnptr ints1)] }] }
    uses := [.init (a "ct_hook_fn") (fnptr ints1), .call "ct_hook" [.data .int, a "ct_hook_fn"]] }]

/-! ### Ops tables -/

private def slot (n : String) (f : FnTy := ints1) : Member := .field ⟨n, .code f⟩
private def table (tag : String) (ms : List Member) : Rec := { tag, body := some ms }

private def driver (ms : List Member) : Release :=
  { records := [table "ct_driver" ms]
    fns := [{ name := "ct_probe", params := [("drivers", .data (one "ct_driver")), ("n", .data .int)] }]
    exchanges := ["open", "close"].map fun n => ⟨n, "ct_driver", [n], [("id", .int)]⟩ }

private def codec (ms : List Member) (roles : List String) : Release :=
  { records := [table "ct_codec" ms]
    fns := [{ name := "ct_codec_get", params := [], ret := .data (one "ct_codec") }]
    exchanges := roles.map fun n => ⟨n, "ct_codec", [n], [("v", .int)]⟩ }

private def codecSlots : List String := ["encode", "decode", "reset"]
private def codecOld : Release := codec (codecSlots.map slot) codecSlots
private def codecUses : List Use :=
  .call "ct_codec_get" [] (.data (one "ct_codec")) ::
    codecSlots.map fun n => .through "ct_codec" [n] [.int]

private def plugin (last : Member) : Release :=
  { records := [table "ct_plugin" [.field ⟨"version", .data .int⟩, slot "run", last]]
    fns := [{ name := "ct_load", params := [("p", .data (one "ct_plugin")), ("v", .data .int)] }]
    exchanges := [⟨"version", "ct_plugin", ["version"], []⟩, ⟨"run", "ct_plugin", ["run"], [value]⟩] }

private def tableEdits : List Edit := [
  { cls := "callback/ops_slot_appended", edit := "ops_slot_added_at_end"
    old := driver [slot "open", slot "close"]
    new := driver [slot "open", slot "close", slot "suspend"]
    uses := [.object "ct_driver", .store "ct_driver" ["open"] (fnptr ints1),
      .store "ct_driver" ["close"] (fnptr ints1),
      .call "ct_probe" [.data (.ptr (.record "ct_driver")), .data .int]] },
  { cls := "callback/ops_slot_inserted", edit := "ops_slot_added_inside"
    old := codecOld
    new := codec (["encode", "level", "decode", "reset"].map slot) codecSlots
    uses := codecUses },
  { cls := "callback/ops_slot_removed", edit := "ops_slot_dropped"
    old := codecOld
    new := codec (["encode", "reset"].map slot) ["encode", "reset"]
    uses := codecUses },
  { cls := "callback/ops_slot_signature_changed", edit := "ops_slot_param_became_double"
    old := codecOld
    new := codec [slot "encode", slot "decode" { params := [.double] }, slot "reset"] codecSlots
    uses := codecUses },
  { cls := "callback/ops_reserved_slot_used", edit := "ops_reserved_became_slot"
    old := plugin (.field ⟨"reserved0", .data (.ptr .void)⟩)
    new := plugin (slot "stop")
    uses := [.object "ct_plugin", .store "ct_plugin" ["version"] (.data .int),
      .store "ct_plugin" ["run"] (fnptr ints1),
      .call "ct_load" [.data (.ptr (.record "ct_plugin")), .data .int]] }]

/-! ### Unions -/

private def f (n : String) (t : CTy) : Field := ⟨n, .data t⟩
private def chars (n : Nat) : Field := f "c" (.array .char n)

/-- A library function over `union tag`; `roles` names the member each side
finds each value in. -/
private def overUnion (fn tag : String) (members : List Field)
    (roles : List (String × String)) (packed := false) : Release :=
  { records := [Rec.union tag members packed]
    fns := [{ name := fn, params := [("v", .data (one tag)), ("n", .data .int)] }]
    exchanges := roles.map fun (role, m) => ⟨role, tag, [m], []⟩ }

private def unionEdit (cls edit fn tag : String) (old new : List Field)
    (was now : List (String × String)) (uses : List Use) (packed := false) : Edit :=
  { cls := "union/" ++ cls, edit
    old := overUnion fn tag old was, new := overUnion fn tag new now packed
    uses := uses ++ [.object tag, .call fn [.data (.ptr (.record tag)), .data .int]] }

private def set (tag m : String) (t : CTy) : Use := .store tag [m] (.data t)
private def get (tag m : String) (t : CTy) : Use := .load tag [m] (.data t)
private def i : Field := f "i" .int
private def intRole : List (String × String) := [("i", "i")]
private def setI (tag : String) : List Use := [set tag "i" .int]

private def valueUses : List Use :=
  [set "ct_value" "f" .float, get "ct_value" "f" .float, set "ct_value" "i" .int]
private def valueEdit (cls edit : String) (new : List Field) : Edit :=
  unionEdit cls edit "ct_value_int" "ct_value" [i, f "f" .float] new intRole intRole valueUses

private def unionEdits : List Edit := [
  valueEdit "union_member_added_absorbed" "union_alternative_added" [i, f "f" .float, chars 4],
  unionEdit "union_member_added_grows" "union_wide_alternative_added" "ct_cell_sum" "ct_cell"
    [i, chars 4] [i, chars 4, f "d" .double] intRole intRole (setI "ct_cell"),
  unionEdit "union_member_removed_absorbed" "union_alternative_dropped" "ct_measure" "ct_sample"
    [f "milli" .int, f "value" .float] [f "milli" .int]
    [("answer", "value")] [("answer", "milli")] [get "ct_sample" "value" .float],
  valueEdit "union_member_removed_absorbed" "union_unread_alternative_dropped" [i],
  unionEdit "union_member_removed_shrinks" "union_wide_alternative_dropped" "ct_wide_sum" "ct_wide"
    [i, f "d" .double] [i] intRole intRole (set "ct_wide" "d" .int :: setI "ct_wide"),
  unionEdit "union_member_retyped_same_size" "union_alternative_float_to_unsigned"
    "ct_real_twice" "ct_real" [i, f "f" .float] [i, f "f" .uint]
    [("real", "f")] [("real", "f")] [set "ct_real" "f" .int],
  unionEdit "union_member_resized" "union_alternative_widened" "ct_cell_sum" "ct_cell"
    [i, chars 4] [i, chars 12] intRole intRole (setI "ct_cell"),
  valueEdit "union_member_renamed" "union_alternative_renamed" [i, f "real" .float],
  unionEdit "union_member_reordered" "union_alternatives_swapped" "ct_word_int" "ct_word"
    [i, f "f" .float] [f "f" .float, i] intRole intRole [.brace "ct_word" .int],
  unionEdit "union_packing_change" "union_became_packed" "ct_pack_sum" "ct_pack"
    [chars 5, i] [chars 5, i] intRole intRole (setI "ct_pack") (packed := true),
  let value := valueEdit "union_added" "union_added_beside" [i, f "f" .float]
  { value with new := { value.new with
      records := value.new.records ++ [Rec.union "ct_pair" [f "s" (.array .short 2), i]] } },
  let mix : Release := { fns := [{ name := "ct_mix", params := [("v", .data .int)] }] }
  { cls := "union/union_removed", edit := "union_dropped"
    old := { mix with records := [Rec.union "ct_bits" [i, f "byte" (.array .char 4)]] }
    new := mix
    uses := [.object "ct_bits", .call "ct_mix" [.data .int], set "ct_bits" "i" .int] },
  let buf := unionEdit "union_opaque" "union_definition_withdrawn" "ct_buf_first" "ct_buf"
    [i, chars 8] [] intRole intRole (setI "ct_buf")
  { buf with new := { buf.new with
      records := [{ tag := "ct_buf", body := none }]
      -- The definition the library keeps to itself.
      hidden := [Rec.union "ct_buf" [i, chars 8]] } }]

/-! ### Anonymous members -/

private def overStruct (fn tag : String) (ms : List Member)
    (roles : List (String × List String)) : Release :=
  { records := [{ tag, body := some ms }]
    fns := [{ name := fn, params := [("v", .data (one tag))] }]
    exchanges := roles.map fun (role, path) => ⟨role, tag, path, []⟩ }

private def anonymousEdit (cls edit fn tag : String) (old new : List Member)
    (was now : List (String × List String)) (uses : List Use) : Edit :=
  { cls := "anonymous_member/" ++ cls, edit
    old := overStruct fn tag old was, new := overStruct fn tag new now
    uses := .object tag :: .call fn [.data (.ptr (.record tag))] :: uses }

private def field (n : String) (t : CTy) : Member := .field (f n t)
private def either (fs : List Field) (name : Option String := none) : Member :=
  .overlay name (fs.map ([·]))
private def same (names : List String) : List (String × List String) :=
  names.map fun n => (n, [n])

private def anonymousEdits : List Edit := [
  anonymousEdit "anonymous_member_added" "anonymous_union_alternative_added"
    "ct_event_key" "ct_event"
    [field "type" .int, either [f "key" .int, f "pos" .float]]
    [field "type" .int, either [f "key" .int, f "pos" .float, f "raw" (.array .char 4)]]
    (same ["type", "key"]) (same ["type", "key"])
    [set "ct_event" "type" .int, set "ct_event" "pos" .float, set "ct_event" "key" .int],
  anonymousEdit "anonymous_member_removed" "anonymous_union_alternative_dropped"
    "ct_poll" "ct_input"
    [field "type" .int, either [f "step" .int, f "ratio" .float]]
    [field "type" .int, either [f "step" .int]]
    [("type", ["type"]), ("answer", ["ratio"])] [("type", ["type"]), ("answer", ["step"])]
    [get "ct_input" "type" .int, get "ct_input" "ratio" .float],
  anonymousEdit "anonymous_member_removed" "anonymous_union_unread_alternative_dropped"
    "ct_event_key" "ct_event"
    [field "type" .int, either [f "key" .int, f "pos" .float]]
    [field "type" .int, either [f "key" .int]]
    (same ["type", "key"]) (same ["type", "key"])
    [set "ct_event" "type" .int, set "ct_event" "pos" .float, set "ct_event" "key" .int],
  anonymousEdit "fields_grouped_in_anonymous" "point_fields_overlaid_with_array"
    "ct_point_sum" "ct_point"
    [field "x" .int, field "y" .int]
    [.overlay none [[f "x" .int, f "y" .int], [f "v" (.array .int 2)]]]
    (same ["x", "y"]) (same ["x", "y"])
    [.brace "ct_point" .int, set "ct_point" "x" .int, get "ct_point" "y" .int],
  anonymousEdit "anonymous_became_named" "anonymous_union_named" "ct_item_n" "ct_item"
    [field "id" .int, either [f "n" .int, f "w" .float]]
    [field "id" .int, either [f "n" .int, f "w" .float] "u"]
    (same ["id", "n"]) [("id", ["id"]), ("n", ["u", "n"])]
    [set "ct_item" "id" .int, set "ct_item" "n" .int],
  anonymousEdit "anonymous_union_grew" "anonymous_union_widened" "ct_msg_tail" "ct_msg"
    [field "kind" .int, either [f "code" .int, f "level" .float], field "tail" .int]
    [field "kind" .int, either [f "code" .int, f "level" .float, f "exact" .double],
      field "tail" .int]
    (same ["kind", "code", "tail"]) (same ["kind", "code", "tail"])
    [set "ct_msg" "kind" .int, set "ct_msg" "code" .int, set "ct_msg" "tail" .int]]

/-! ### Types the header declares and does not define -/

private def declared (tag : String) : Rec := { tag, body := none }
private def to (tag : String) : DTy := .data (.ptr (.record tag))

private def task : Release :=
  { records := [declared "ct_task"]
    fns := [{ name := "ct_task_new", params := [("v", .data .int)], ret := to "ct_task" },
      { name := "ct_task_id", params := [("t", .data (one "ct_task"))] }] }

private def conn (tag : String) : Release :=
  { aliases := [("ct_conn", .data (.record tag))], records := [declared tag]
    fns := [{ name := "ct_connect", params := [("port", .data .int)], ret := .data (.ptr (.alias "ct_conn")) },
      { name := "ct_conn_port", params := [("c", .data (.ptr (.const (.alias "ct_conn"))))] }] }

private def stream (tag : String) : Release :=
  { aliases := [("ct_stream", to tag)], records := [declared "ct_file", declared "ct_pipe"]
    fns := [{ name := "ct_stream_open", params := [("fd", .data .int)], ret := a "ct_stream" },
      { name := "ct_stream_fd", params := [("s", a "ct_stream")] }] }

private def level : Release := { fns := [{ name := "_Z8ct_levelv", params := [] }] }

private def opaqueEdits : List Edit := [
  { cls := "forward_declaration/forward_added", edit := "incomplete_struct_added"
    old := task, new := { task with records := task.records ++ [declared "ct_pool"] }
    uses := [.call "ct_task_new" [.data .int] (to "ct_task"), .call "ct_task_id" [to "ct_task"]] },
  { cls := "forward_declaration/forward_removed", edit := "incomplete_class_dropped"
    old := { level with records := [declared "CtLogger"] }, new := level
    uses := [.names "CtLogger", .call "_Z8ct_levelv" []] },
  { cls := "forward_declaration/tag_renamed", edit := "opaque_tag_renamed"
    old := conn "ct_conn_st", new := conn "ct_connection"
    uses := [.call "ct_connect" [.data .int] (.data (.ptr (.alias "ct_conn"))),
      .call "ct_conn_port" [.data (.ptr (.alias "ct_conn"))]] },
  { cls := "forward_declaration/handle_retargeted", edit := "handle_names_other_struct"
    old := stream "ct_file", new := stream "ct_pipe"
    uses := [.call "ct_stream_open" [.data .int] (a "ct_stream"),
      .call "ct_stream_fd" [a "ct_stream"]] }]

/-! ### Typedefs -/

private def typed (aliases : Aliases) (fn : String) (param : DTy)
    (ret : DTy := .data .int) (clinkage := true) : Release :=
  { aliases, fns := [{ name := fn, params := [("v", param)], ret, clinkage }] }

private def count (n : String) : Release :=
  typed [(n, .data .int)] "ct_next" (a n)

private def typedefEdit (cls edit : String) (old new : Release) (uses : List Use) : Edit :=
  { cls := "typedef/" ++ cls, edit, old, new, uses }

private def countUses : List Use :=
  [.init (a "ct_count") (.data .int), .call "ct_next" [a "ct_count"]]

/-- `typedef from name; ret fn(name);`, called with a value of the typedef. -/
private def retyped (cls edit name fn : String) (old new : CTy) (clinkage := false) : Edit :=
  let side (t : CTy) :=
    { typed [(name, .data t)] fn (a name) (clinkage := clinkage) with cxx := !clinkage }
  typedefEdit cls edit (side old) (side new)
    [.init (a name) (.data .int), .call fn [a name]]

private def handle (target : CTy) : Release :=
  { cxx := true, aliases := [("khandle", .data (.ptr target))], records := [declared "KHC"]
    fns := [{ name := "_Z6kh_newv", params := [], ret := a "khandle" }] }

private def fetch (target : CTy) : Release :=
  { aliases := [("ct_out", .data (.ptr target))]
    fns := [{ name := "ct_fetch", params := [("key", .data .int), ("out", a "ct_out")] }] }

private def typedefEdits : List Edit := [
  typedefEdit "retarget_pointee" "typedef_out_pointee_widened" (fetch .int) (fetch .long)
    [.call "ct_fetch" [.data .int, .data (.ptr .int)]],
  retyped "retarget_size_change" "typedef_len_widened" "ct_len" "ct_half" .int .long
    (clinkage := true),
  typedefEdit "typedef_removed" "typedef_count_dropped" (count "ct_count")
    (typed [] "ct_next" (.data .int)) countUses,
  typedefEdit "typedef_renamed" "typedef_count_renamed" (count "ct_count") (count "ct_number")
    countUses,
  -- C++ mangles the type a typedef names. The rest are operators of `cxx_more`.
  retyped "retarget_same_size" "typedef_slot_became_unsigned" "CtSlot" "ct_slot_at" .int .uint,
  retyped "retarget_same_size" "typedef_retargeted_same_size" "TdS" "tds_use" .int .uint,
  retyped "retarget_same_size" "typedef_unary_transform_retargeted" "TdUnary" "td_unary"
    .short .ushort,
  typedefEdit "retarget_pointee" "handle_typedef_retargeted" (handle (.record "KHC"))
    (handle .void) [.call "_Z6kh_newv" [] (a "khandle"), .call "_Z6kh_newv" [] (to "KHC")],
  retyped "respelled" "typedef_respelled_as_alias" "TdR" "tdr_use" .int .int,
  typedefEdit "typedef_added" "typedef_added" (count "ct_count")
    { count "ct_count" with aliases := (count "ct_count").aliases ++ [("TdNew", .data .int)] }
    countUses]

def edits : List Edit :=
  callbackEdits ++ noexceptEdits ++ callbackTypedefEdits ++ tableEdits ++ unionEdits ++
    anonymousEdits ++ opaqueEdits ++ typedefEdits

theorem old_side_valid : edits.all Edit.wellFormed = true := by decide +kernel

def rows : List Row := edits.map Edit.row

end AbiLean.ApiBasis.CTypes
