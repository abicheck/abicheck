import AbiLean.ApiBasis.Pairs.Stage

/-!
# The edits, each one change of a release

The list of `abiforge/model/pairs/edits.py`, in its order. An edit is `none` on a
release without the declaration it changes.
-/
namespace AbiLean.ApiBasis.Pairs

abbrev Change := Release → Option Release

structure Edit where
  name : String
  change : Change
  /-- The edit it repairs, without which the header is ill-formed. -/
  after : String := ""

/-- One change after another. -/
def seq (cs : List Change) : Change := fun r => cs.foldlM (fun r c => c r) r

private def onFirst {α : Type} (p : α → Bool) (f : α → Option α) : List α → Option (List α)
  | [] => none
  | x :: xs => if p x then (f x).map (· :: xs) else (onFirst p f xs).map (x :: ·)

/-! ## Records -/

/-- No header shows an edit of a definition that is withdrawn. -/
def onRec (n : String) (f : Rec → Option Rec) : Change := fun r =>
  (onFirst (·.name = n) (fun c => if c.visible then f c else none) r.records).map fun rs => { r with records := rs }

def onField (t n : String) (f : Field → Field) : Change :=
  onRec t fun c => (onFirst (·.name = n) (some ∘ f) c.fields).map fun fs => { c with fields := fs }

private def fresh (name : String) (ty : Ty) (bound : Option Num := none) : Field :=
  { name, ty, bound }

def insertBefore (t : String) (at' : Option String) (f : Field) : Change :=
  onRec t fun c => match at' with
    | none => some { c with fields := c.fields ++ [f] }
    | some n => if c.fields.any (·.name = n) then
        let i := c.fields.findIdx (·.name = n)
        some { c with fields := c.fields.take i ++ f :: c.fields.drop i }
      else none

def dropField (t n : String) : Change := onRec t fun c =>
  if c.fields.any (·.name = n) then
    some { c with fields := c.fields.eraseP (·.name = n) } else none

def swapFields (t a b : String) : Change := onRec t fun c =>
  match c.fields.find? (·.name = a), c.fields.find? (·.name = b) with
  | some x, some y => some { c with fields := c.fields.map fun f =>
      if f.name = a then y else if f.name = b then x else f }
  | _, _ => none

def addRec (c : Rec) : Change := fun r => some { r with records := r.records ++ [c] }
def dropRec (n : String) : Change := fun r =>
  if (r.record n).isSome then some { r with records := r.records.eraseP (·.name = n) } else none

private def onLastBase (f : String × Access → String × Access) : Change :=
  onRec "PcRec" fun c => c.bases.getLast?.map fun b => { c with bases := c.bases.dropLast ++ [f b] }

/-! ## Enums -/

abbrev Items := List (String × Option Int)

def onItems (e : String) (f : Items → Option Items) : Change := fun r =>
  (onFirst (·.name = e) (fun (e : En) => (f e.items).map fun is => { e with items := is }) r.enums).map
    fun es => { r with enums := es }

def onEnum (e : String) (f : En → En) : Change := fun r =>
  (onFirst (·.name = e) (some ∘ f) r.enums).map fun es => { r with enums := es }

private def setItem (n : String) (to : String × Option Int → String × Option Int) :
    Items → Option Items := onFirst (·.1 = n) (some ∘ to)

def dropEnum (n : String) : Change := fun r =>
  if (r.enum n).isSome then some { r with enums := r.enums.eraseP (·.name = n) } else none

/-- The same edits of each kind of enum: `enum`, `enum : int`, `enum class`. -/
def enumEdits (tag e old pre mid last : String) (kind : Nat) : List Edit :=
  let add (n : String) (v : Option Int) : Change := onItems e fun is => some (is ++ [(pre ++ n, v)])
  [⟨tag ++ "_enumerator_inserted", onItems e fun is =>
      some (is.take 1 ++ (pre ++ "added", none) :: is.drop 1), ""⟩,
   ⟨tag ++ "_enumerator_appended", add "appended" (some 40), ""⟩,
   ⟨tag ++ "_enumerator_alias_added", add "alias" (some 1), ""⟩,
   ⟨tag ++ "_enumerator_renamed", onItems e (setItem mid fun x => (pre ++ "center", x.2)), ""⟩,
   ⟨tag ++ "_enumerator_values_swapped", onItems e fun is =>
      (setItem mid (fun x => (x.1, some 3)) is).bind (setItem last fun x => (x.1, some 2)), ""⟩,
   ⟨tag ++ "_enumerator_value_changed", onItems e (setItem last fun x => (x.1, some 7)), ""⟩,
   ⟨tag ++ "_enumerator_removed", onItems e fun is =>
      if is.any (·.1 = last) then some (is.eraseP (·.1 = last)) else none, ""⟩,
   ⟨tag ++ "_underlying_type_change", onEnum e fun e => { e with bytes := 8 }, ""⟩,
   ⟨tag ++ "_enum_added", fun r => some { r with
      enums := r.enums ++ [{ name := "PcNew_" ++ tag, items := [(pre ++ "fresh", some 1)] }] }, ""⟩,
   ⟨tag ++ "_enum_removed", dropEnum old, ""⟩,
   ⟨tag ++ "_enumerator_appended_again", add "appended_too" (some 41), ""⟩,
   ⟨tag ++ "_scoped_change", onEnum e fun e => { e with isScoped := kind ≠ 2 }, ""⟩] ++
  if kind = 0 then [] else
    -- `enum E : int;` leaves the name and takes the enumerators.
    [⟨tag ++ "_became_opaque", fun r => (dropEnum old r).map fun r =>
      { r with names := r.names ++ [old] }, ""⟩]

/-! ## Functions -/

def onFunc (id : String) (f : Func → Option Func) : Change := fun r =>
  (onFirst (·.id = id) f r.funcs).map fun fs => { r with funcs := fs }
def onFn (id : String) (f : Fn → Fn) : Change :=
  onFunc id fun g => some { g with fn := f g.fn }
def onParams (id : String) (f : List Param → Option (List Param)) : Change :=
  onFunc id fun g => (f g.params).map fun ps => { g with params := ps }
def onParam (id n : String) (f : Param → Param) : Change :=
  onParams id (onFirst (·.name = n) (some ∘ f))
def addFunc (f : Func) : Change := fun r => some { r with funcs := r.funcs ++ [f] }
def dropFunc (id : String) : Change := fun r =>
  if (r.func id).isSome then some { r with funcs := r.funcs.eraseP (·.id = id) } else none
def addName (n : String) : Change := fun r => some { r with names := r.names ++ [n] }
def dropName (n : String) : Change := fun r =>
  if r.names.contains n then some { r with names := r.names.erase n } else none

private def dropParam (n : String) (ps : List Param) : Option (List Param) :=
  if ps.any (·.name = n) then some (ps.eraseP (·.name = n)) else none
private def swapParams (a b : String) (ps : List Param) : Option (List Param) :=
  match ps.find? (·.name = a), ps.find? (·.name = b) with
  | some x, some y => some (ps.map fun p => if p.name = a then y else if p.name = b then x else p)
  | _, _ => none
/-- Before the first parameter with a default: every old call lacks it. -/
private def addParam (ps : List Param) : Option (List Param) :=
  let i := ps.findIdx (·.default.isSome)
  some (ps.take i ++ { name := "extra", ty := .int } :: ps.drop i)
/-- To the last parameter of the old list without one: only it can go first. -/
private def addDefault (ps : List Param) : Option (List Param) :=
  let i := ps.findIdx (·.default.isSome)
  match i, ps[i - 1]? with
  | 0, _ | _, none => none
  | _, some p => if p.name = "b" && p.ty = .int then
      some (ps.take (i - 1) ++ { p with default := some (.lit 5) } :: ps.drop i) else none
private def dropDefault (ps : List Param) : Option (List Param) :=
  onFirst (·.default.isSome) (fun p => some { p with default := none }) ps
private def changeDefault (ps : List Param) : Option (List Param) :=
  onFirst (·.name = "c")
    (fun p => p.default.map fun _ => { p with default := some (.lit 9) }) ps

private def like (f : Fn) (value : Int) (constQual := false) : Fn :=
  { f with value, constQual, isNoexcept := false, placement := .library, access := .pub }

/-- The edits a function and a member function share, on one overload set. -/
def callEdits (isMethod : Bool) (id other tag : String) (value : Int) (c : Num) : List Edit :=
  let own : Fn := if isMethod then member "PcObj" "get" value else { name := "pc_call", value }
  let e (n : String) (c : Change) : Edit := ⟨tag ++ "_" ++ n, c, ""⟩
  [e "param_retyped" (onParam id "b" fun p => { p with ty := .double }),
   e "param_retyped_pointer" (onParam id "p" fun p => { p with ty := .ptr (.const .void) }),
   e "param_pointee_cv" (onParam id "p" fun p => { p with ty := .ptr (.const .int) }),
   e "param_removed" (onParams id (dropParam "k")),
   e "param_added" (onParams id addParam),
   e "param_renamed" (onParam id "a" fun p => { p with name := "renamed" }),
   e "default_added" (onParams id addDefault),
   e "default_removed" (onParams id dropDefault),
   e "default_changed" (onParams id changeDefault),
   e "return_retyped" (onFn id fun f => { f with ret := .double }),
   e "overload_added_catching_text" (addFunc
     { id := tag ++ "_catches", fn := like own 207 isMethod,
       params := [{ name := "s", ty := .ptr (.const .void) }] }),
   e "overload_added_with_fewer_parameters" (addFunc
     { id := tag ++ "_shorter", fn := like own (value + 1), params := (arguments c).dropLast }),
   e "became_inline" (onFn id fun f => { f with placement := .client })] ++
  if isMethod then [e "overload_removed" (dropFunc other), e "method_removed" (dropFunc "hold")]
  else [e "params_reordered" (onParams id (swapParams "k" "p")),
    e "overload_dropped" (dropFunc other)]

private def number (name : String) (weight : Int := 0) : Param := { name, ty := .int, weight }
private def newFn (name : String) (ps : List Param) (value : Int := 1) (id : String := name) :
    Change := addFunc { id, fn := { name, value }, params := ps }
private def newMember (c name : String) (ps : List Param) (value : Int := 1)
    (id : String := name) (f : Fn → Fn := (·)) : Change :=
  addFunc { id, fn := f (member c name value), params := ps }
private def refTo (c : String) : Ty := .ref (.const (.named c))

/-- In front of the slot `before`, or behind every slot. -/
private def newSlot (c name : String) (before : Option String) (value : Int := 1)
    (pure := false) : Change := fun r =>
  let f := { slot c name value [number "v" 1] with pure }
  match before with
  | none => some { r with funcs := r.funcs ++ [f] }
  | some b => if (r.func b).isSome then
      let i := r.funcs.findIdx (·.id = b)
      some { r with funcs := r.funcs.take i ++ f :: r.funcs.drop i }
    else none

private def swapFuncs (a b : String) : Change := fun r =>
  match r.func a, r.func b with
  | some x, some y => some { r with funcs := r.funcs.map fun f =>
      if f.id = a then y else if f.id = b then x else f }
  | _, _ => none

/-! ## Names, macros and objects -/

def setTypedef (n : String) (t : Ty) : Change := fun r =>
  if (r.typedefs.lookup n).isSome then
    some { r with typedefs := r.typedefs.map fun d => if d.1 = n then (n, t) else d } else none
def addTypedef (n : String) (t : Ty) : Change := fun r =>
  some { r with typedefs := r.typedefs ++ [(n, t)] }
def dropTypedef (n : String) : Change := fun r =>
  if (r.typedefs.lookup n).isSome then
    some { r with typedefs := r.typedefs.filter (·.1 ≠ n) } else none

def setMacro (n : String) (m : Macro) : Change := fun r =>
  if (r.macros.lookup n).isSome then
    some { r with macros := r.macros.map fun d => if d.1 = n then (n, m) else d } else none
def addMacro (n : String) (m : Macro) : Change := fun r =>
  some { r with macros := r.macros ++ [(n, m)] }
def dropMacro (n : String) : Change := fun r =>
  if (r.macros.lookup n).isSome then
    some { r with macros := r.macros.filter (·.1 ≠ n) } else none
/-- The macro's value and type under the same name, no longer a macro. -/
def sameMeaning (n mark : String) : Change := fun r =>
  if (r.macros.lookup n).isSome then some { r with names := r.names ++ [mark] } else none

def onObj (n : String) (f : Obj → Obj) : Change := fun r =>
  (onFirst (·.name = n) (some ∘ f) r.objects).map fun os => { r with objects := os }
def addObj (n : String) : Change := fun r =>
  some { r with objects := r.objects ++ [{ name := n, ty := .int }] }
def dropObj (n : String) : Change := fun r =>
  if (r.object n).isSome then some { r with objects := r.objects.eraseP (·.name = n) } else none

private def onBox (f : Box → Box) : Change := fun r => some { r with box := f r.box }
private def silent : Change := fun r => some r

private def anonymous (new : Field) : Change := insertBefore "PcAnon" none new

private def inNamespace (id n : String) : Change := onFn id fun f =>
  { f with scope := if n = "" then [] else [n] }

def edits : List Edit := [
  ⟨"head_removed", dropField "PcRec" "id", ""⟩,
  ⟨"middle_removed", dropField "PcRec" "num", ""⟩,
  ⟨"tail_removed", dropField "PcRec" "last", ""⟩,
  ⟨"cell_middle_removed", dropField "PcCell" "sub", ""⟩,
  ⟨"cell_tail_removed", dropField "PcCell" "edge", ""⟩,
  ⟨"head_inserted", insertBefore "PcRec" (some "tag") (fresh "fresh_first" (.named "unsigned")), ""⟩,
  ⟨"middle_inserted", insertBefore "PcRec" (some "count") (fresh "fresh_middle" .int), ""⟩,
  ⟨"gap_filled", insertBefore "PcRec" (some "num") (fresh "fresh_gap" .char), ""⟩,
  ⟨"tail_inserted", insertBefore "PcRec" none (fresh "fresh_last" .int), ""⟩,
  ⟨"cell_tail_filled", insertBefore "PcCell" none (fresh "fresh_edge" (.named "unsigned short")), ""⟩,
  ⟨"members_swapped", swapFields "PcRec" "tag" "kind", ""⟩,
  ⟨"member_grown", onField "PcRec" "count" ({ · with ty := .long }), ""⟩,
  ⟨"cell_member_grown", onField "PcCell" "size" ({ · with ty := .long }), ""⟩,
  ⟨"member_shrunk", onField "PcRec" "id" ({ · with ty := .named "short" }), ""⟩,
  ⟨"cell_member_shrunk", onField "PcCell" "key" ({ · with ty := .int }), ""⟩,
  ⟨"cell_member_refit", onField "PcCell" "len" ({ · with ty := .named "float" }), ""⟩,
  ⟨"base_member_refit", onField "PcSide" "side" ({ · with ty := .named "float" }), ""⟩,
  ⟨"member_aligned", onField "PcRec" "tag" ({ · with align := 16 }), ""⟩,
  ⟨"cell_member_aligned", onField "PcCell" "sub" ({ · with align := 4 }), ""⟩,
  ⟨"array_grown", onField "PcRec" "text" ({ · with bound := some (.mac "PC_LEN" 4) }), ""⟩,
  ⟨"array_filled_gap", onField "PcRec" "text" ({ · with bound := some (.mac "PC_LEN" 1) }), ""⟩,
  ⟨"array_shrunk", onField "PcRec" "text" ({ · with bound := some (.mac "PC_LEN" (-2)) }), ""⟩,
  ⟨"array_left_gap", onField "PcRec" "text" ({ · with bound := some (.mac "PC_LEN" (-1)) }), ""⟩,
  ⟨"became_bitfield", onField "PcRec" "count" ({ · with bits := some 20 }), ""⟩,
  ⟨"lost_bitfield", onField "PcRec" "hi" ({ · with bits := none }), ""⟩,
  ⟨"bits_widened", onField "PcRec" "hi" ({ · with bits := some 6 }), ""⟩,
  ⟨"bits_moved", onField "PcRec" "hi" ({ · with bits := some 30 }), ""⟩,
  ⟨"member_renamed", onField "PcRec" "tag" ({ · with name := "mark" }), ""⟩,
  ⟨"cell_member_renamed", onField "PcCell" "code" ({ · with name := "cipher" }), ""⟩,
  ⟨"member_const", onField "PcRec" "count" ({ · with isConst := true }), ""⟩,
  ⟨"member_private", onField "PcRec" "id" ({ · with access := .priv }), ""⟩,
  ⟨"cell_packed", onRec "PcCell" fun c => some { c with packed := true }, ""⟩,
  ⟨"record_aligned", onRec "PcRec" fun c => some { c with align := 32 }, ""⟩,
  ⟨"record_nontrivial", onRec "PcRec" fun c => some { c with dtor := true }, ""⟩,
  ⟨"info_opaque", onRec "PcInfo" fun c => some { c with visible := false }, ""⟩,
  ⟨"spare_removed", dropRec "PcSpare", ""⟩,
  ⟨"record_added", addRec { name := "PcFresh", fields := [fresh "fresh" .int] }, ""⟩,
  ⟨"record_added_again", addRec { name := "PcFreshTwo", fields := [fresh "fresh_two" .int] }, ""⟩,
  ⟨"member_initialized", onField "PcRec" "count" ({ · with initial := some 1 }), ""⟩,
  ⟨"base_removed", onRec "PcRec" fun c =>
    if c.bases.contains ("PcBase", .pub) then some { c with bases := c.bases.erase ("PcBase", .pub) }
    else none, ""⟩,
  ⟨"base_added", seq [addRec { name := "PcExtra", fields := [fresh "extra" .int] },
    onRec "PcRec" fun c => some { c with bases := ("PcExtra", .pub) :: c.bases }], ""⟩,
  ⟨"bases_swapped", onRec "PcRec" fun c => some { c with bases := c.bases.reverse }, ""⟩,
  ⟨"base_grown", insertBefore "PcSide" none (fresh "fresh_side" .int), ""⟩,
  ⟨"base_private", onLastBase fun b => (b.1, .priv), ""⟩] ++
  enumEdits "enum" "PcKind" "PcOldKind" "PC_" "PC_B" "PC_C" 0 ++
  enumEdits "enum_fixed_underlying" "PcLevel" "PcOldLevel" "PC_L_" "PC_MID" "PC_TOP" 1 ++
  enumEdits "enum_class" "PcMode" "PcOldMode" "" "even" "fast" 2 ++ [
  ⟨"typedef_grown", setTypedef "PcNum" .long, ""⟩,
  ⟨"typedef_retargeted", setTypedef "PcNum" (.named "unsigned"), ""⟩,
  ⟨"typedef_pointee", setTypedef "PcLink" (.ptr (.named "PcRec")), ""⟩,
  ⟨"typedef_removed", dropTypedef "PcSame", ""⟩,
  ⟨"typedef_added", addTypedef "PcFreshNum" .int, ""⟩,
  ⟨"typedef_added_for_record", addTypedef "PcSpare" (.named "PcTwin"), "spare_removed"⟩,
  ⟨"typedef_added_for_union", addTypedef "PcOldData" (.named "PcTwinData"), "union_removed"⟩,
  ⟨"forward_removed", dropName "PcLost", ""⟩,
  ⟨"forward_added", addName "PcFound", ""⟩,
  ⟨"handle_retargeted", setTypedef "PcHandle" (.ptr (.named "PcOther")), ""⟩,
  ⟨"union_added_absorbed", insertBefore "PcData" none (fresh "fresh_half" (.named "short")), ""⟩,
  ⟨"union_added_grows", insertBefore "PcData" none (fresh "fresh_wide" .double), ""⟩,
  ⟨"union_removed_absorbed", dropField "PcData" "real", ""⟩,
  ⟨"union_retyped", onField "PcData" "real" ({ · with ty := .named "unsigned" }), ""⟩,
  ⟨"union_resized", onField "PcData" "real" ({ · with ty := .double }), ""⟩,
  ⟨"union_renamed", onField "PcData" "real" ({ · with name := "decimal" }), ""⟩,
  ⟨"union_removed", dropRec "PcOldData", ""⟩,
  ⟨"union_added", addRec { name := "PcFreshData", fields := [fresh "fresh_int" .int], union := true }, ""⟩,
  ⟨"callback_param_added", setTypedef "PcHook" (.ptr (.named "int(int,int)")), ""⟩,
  ⟨"callback_param_removed", setTypedef "PcHook" (.ptr (.named "int()")), ""⟩,
  ⟨"callback_param_retyped", setTypedef "PcHook" (.ptr (.named "int(double)")), ""⟩,
  ⟨"callback_return_changed", setTypedef "PcHook" (.ptr (.named "double(int)")), ""⟩,
  ⟨"callback_typedef_removed", dropTypedef "PcOldHook", ""⟩,
  ⟨"callback_typedef_added", addTypedef "PcFreshHook" hook, ""⟩,
  ⟨"slot_appended", insertBefore "PcTab" none (fresh "fresh_slot" (.named "PcHook")), ""⟩,
  ⟨"slot_inserted", insertBefore "PcTab" (some "stop") (fresh "fresh_step" (.named "PcHook")), ""⟩,
  ⟨"slot_reserved_used", seq [dropField "PcTab" "reserved",
    insertBefore "PcTab" (some "stop") (fresh "fresh_used" (.named "PcHook"))], ""⟩] ++
  callEdits false "pc_call" "pc_call_text" "call" 100 (.mac "PC_STEP") ++ [
  ⟨"function_added", newFn "pc_fresh" [number "v"], ""⟩,
  ⟨"function_added_again", newFn "pc_fresh_two" [{ name := "r", ty := .named "PcRec" }], ""⟩,
  ⟨"function_renamed", onFn "pc_name" ({ · with name := "pc_title" }), ""⟩,
  ⟨"function_removed", dropFunc "pc_name", ""⟩,
  ⟨"function_exception_spec", onFn "pc_call" ({ · with isNoexcept := true }), ""⟩,
  ⟨"function_out_of_line", onFn "pc_twice" ({ · with placement := .library, value := 0 }), ""⟩] ++
  callEdits true "get" "get_text" "get" 500 (.lit 4) ++ [
  ⟨"method_added", newMember "PcObj" "fresh" [number "v"], ""⟩,
  ⟨"method_added_again", newMember "PcObj" "fresh_two" [number "v"], ""⟩,
  ⟨"method_renamed", onFn "quiet" ({ · with name := "silent" }), ""⟩,
  ⟨"private_method_added", newMember "PcObj" "get" [{ name := "s", ty := .ptr .char }] 1
    "get_private" ({ · with access := .priv }), ""⟩,
  ⟨"private_method_removed", dropFunc "hidden", ""⟩,
  ⟨"method_defaulted_param", onParams "get" fun ps =>
    some (ps ++ [{ number "d" with default := some (.lit 0) }]), ""⟩,
  ⟨"method_param_to_reference", onParam "get" "b" ({ · with ty := .ref (.const .int) }), ""⟩,
  ⟨"method_const", onFn "get" ({ · with constQual := true }), ""⟩,
  ⟨"method_lost_const", onFn "get_text" ({ · with constQual := false }), ""⟩,
  ⟨"method_ref_qualified", seq [onFn "get" ({ · with refQual := .lvalue }),
    onFn "get_text" ({ · with refQual := .lvalue })], ""⟩,
  -- The new body gives what the old one gave.
  ⟨"method_static", onFn "get" ({ · with member := false }), ""⟩,
  ⟨"method_lost_static", onFn "make" ({ · with member := true }), ""⟩,
  ⟨"method_private", onFn "get" ({ · with access := .priv }), ""⟩,
  ⟨"method_public", onFn "hidden" ({ · with access := .pub }), ""⟩,
  ⟨"method_noexcept", onFn "get" ({ · with isNoexcept := true }), ""⟩,
  ⟨"method_lost_noexcept", onFn "quiet" ({ · with isNoexcept := false }), ""⟩,
  ⟨"method_out_of_line", onFn "near" ({ · with placement := .library }), ""⟩,
  ⟨"method_deleted", onFn "get_text" ({ · with placement := .deleted }), ""⟩,
  ⟨"ctor_added", newMember "PcObj" "PcObj" [number "a", number "b"] 430 "ctor_two", ""⟩,
  ⟨"ctor_removed", dropFunc "ctor_text", ""⟩,
  ⟨"ctor_param_added", onParams "ctor_rec" fun ps => some (ps ++ [number "w"]), ""⟩,
  ⟨"ctor_param_defaulted", onParams "ctor_rec" fun ps =>
    some (ps ++ [{ number "d" with default := some (.lit 0) }]), ""⟩,
  ⟨"ctor_param_retyped", onParam "ctor_rec" "v" ({ · with ty := .double }), ""⟩,
  ⟨"ctor_explicit", onFn "ctor" ({ · with isExplicit := true }), ""⟩,
  ⟨"ctor_converting", onFn "ctor_text" ({ · with isExplicit := false }), ""⟩,
  ⟨"ctor_private", onFn "ctor_rec" ({ · with access := .priv }), ""⟩,
  ⟨"dtor_added", newMember "PcObj" "~PcObj" [] 0, ""⟩,
  ⟨"copy_added", newMember "PcObj" "PcObj" [{ name := "o", ty := refTo "PcObj" }] 0 "ctor_copy", ""⟩,
  ⟨"member_operator_added", newMember "PcObj" "operator*" [number "v"], ""⟩,
  ⟨"member_operator_removed", dropFunc "plus", ""⟩,
  ⟨"operator_added", newFn "operator/" [{ name := "o", ty := refTo "PcObj" }, number "v"], ""⟩,
  ⟨"operator_added_catching", newFn "operator+"
    [{ name := "o", ty := refTo "PcObj" }, { name := "v", ty := .long }] 1 "free_plus", ""⟩,
  ⟨"operator_removed", dropFunc "minus", ""⟩,
  ⟨"friend_function_added", addName "pc_fresh_friend", ""⟩,
  ⟨"friend_function_removed", dropName "pc_peek", ""⟩,
  ⟨"friend_class_added", addName "friend PcFreshFriend", ""⟩,
  ⟨"friend_class_removed", silent, ""⟩,
  ⟨"nested_added", addName "FreshItem", ""⟩,
  ⟨"nested_removed", dropName "Item", ""⟩,
  ⟨"member_template_added", addName "fresh_as", ""⟩,
  ⟨"member_template_removed", dropName "as", ""⟩,
  ⟨"static_added", addObj "fresh_total", ""⟩,
  ⟨"static_removed", dropObj "old_total", ""⟩,
  ⟨"static_value_changed", onObj "limit" ({ · with constant := some 5 }), ""⟩,
  ⟨"static_constexpr", onObj "limit" ({ · with constant := some 4 }), ""⟩,
  ⟨"static_const", onObj "total" ({ · with ty := .int, isConst := true, access := .pub }), ""⟩,
  ⟨"virtual_appended", newSlot "PcShape" "fresh_end" none, ""⟩,
  ⟨"virtual_inserted", newSlot "PcShape" "fresh_slot" (some "rim"), ""⟩,
  ⟨"virtual_removed", dropFunc "rim", ""⟩,
  ⟨"virtual_swapped", swapFuncs "edge" "top", ""⟩,
  ⟨"virtual_retyped", onParam "area" "v" ({ · with ty := .double }), ""⟩,
  ⟨"virtual_pure", onFunc "top" fun f => some { f with pure := true }, ""⟩,
  ⟨"pure_virtual_added", newSlot "PcShape" "fresh_pure" none 1 true, ""⟩,
  ⟨"method_virtual", onFunc "flat" fun f => some { f with isVirtual := true }, ""⟩,
  -- `= 0` needs `virtual`.
  ⟨"method_nonvirtual", onFunc "top" fun f =>
    if f.pure then none else some { f with isVirtual := false }, ""⟩,
  ⟨"override_added", addFunc (slot "PcRound" "area" 600
    [{ name := "r", ty := .named "PcRec", weight := 1 }, number "v" 1] "round_area"), ""⟩,
  ⟨"override_removed", dropFunc "round_edge", ""⟩,
  ⟨"class_final", fun r => some { r with final := r.final ++ ["PcRound"] }, ""⟩,
  ⟨"virtual_noexcept", onFn "rim" ({ · with isNoexcept := true }), ""⟩,
  ⟨"macro_bound_changed", setMacro "PC_LEN" (.object 10), ""⟩,
  ⟨"macro_default_changed", setMacro "PC_STEP" (.object 4), ""⟩,
  ⟨"macro_removed", dropMacro "PC_GONE", ""⟩,
  ⟨"macro_added", addMacro "PC_FRESH" (.object 8), ""⟩,
  ⟨"macro_added_for_function", fun r =>
    some { r with renames := r.renames ++ [("pc_name", "pc_title")] }, "function_renamed"⟩,
  ⟨"macro_added_for_member", fun r =>
    some { r with renames := r.renames ++ [("tag", "mark")] }, "member_renamed"⟩,
  ⟨"macro_retyped", setMacro "PC_FORM" (.object 7 true), ""⟩,
  ⟨"macro_constant", sameMeaning "PC_GONE" "enumerator PC_GONE", ""⟩,
  ⟨"macro_body_changed", setMacro "PC_TWICE" (.call 1 3 0), ""⟩,
  ⟨"macro_function_added", addMacro "PC_FRESH_CALL" (.call 1 1 0), ""⟩,
  ⟨"macro_function_removed", dropMacro "PC_PLUS", ""⟩,
  ⟨"macro_params_changed", setMacro "PC_TWICE" (.call 2 0 0), ""⟩,
  ⟨"macro_became_function", sameMeaning "PC_PLUS" "function PC_PLUS", ""⟩,
  ⟨"inline_added", addFunc { id := "pc_fresh_inline", fn := { name := "pc_fresh_inline", placement := .client } }, ""⟩,
  ⟨"inline_removed", dropFunc "pc_plain", ""⟩,
  ⟨"inline_body_changed", onFn "pc_twice" ({ · with value := 2 }), ""⟩,
  ⟨"inline_constexpr", onFn "pc_plain" ({ · with isConstexpr := true }), ""⟩,
  ⟨"inline_lost_constexpr", onFn "pc_fixed" ({ · with isConstexpr := false }), ""⟩,
  ⟨"object_added", addObj "pc_fresh_count", ""⟩,
  ⟨"object_removed", dropObj "pc_old_count", ""⟩,
  -- What a mutable object starts with is no part of the interface.
  ⟨"object_value_changed", silent, ""⟩,
  ⟨"object_grown", onObj "pc_pair" ({ · with count := 3 }), ""⟩,
  ⟨"object_retyped", onObj "pc_rate" ({ · with ty := .named "float" }), ""⟩,
  ⟨"object_const", onObj "pc_count" ({ · with isConst := true }), ""⟩,
  ⟨"template_layout_changed", onBox ({ · with extra := true }), ""⟩,
  ⟨"template_member_removed", onBox ({ · with first := false }), ""⟩,
  ⟨"template_default_changed", onBox ({ · with arg := 4 }), ""⟩,
  ⟨"template_param_added", silent, ""⟩,
  ⟨"template_added", addName "PcFreshBox", ""⟩,
  ⟨"template_removed", dropName "PcOldBox", ""⟩,
  ⟨"function_template_removed", dropName "pc_min", ""⟩,
  ⟨"function_template_added", addName "pc_fresh_abs", ""⟩,
  ⟨"function_template_overloaded", addName "pc_max of three", ""⟩,
  ⟨"function_template_signature", fun r =>
    if r.names.contains "pc_max of three" then none else dropName "pc_max" r, ""⟩,
  ⟨"partial_removed", onBox ({ · with pointers := false }), ""⟩,
  ⟨"partial_added", addName "PcBox<T, 7>", ""⟩,
  ⟨"alias_changed", onBox ({ · with wide := 5 }), ""⟩,
  ⟨"alias_added", addName "PcFreshAlias", ""⟩,
  ⟨"alias_removed", dropName "PcOldWide", ""⟩,
  ⟨"using_removed", dropName "PcIn", ""⟩,
  ⟨"using_added", addName "PcTwo", ""⟩,
  ⟨"using_added_for_record", addTypedef "PcSpare" (.named "PcTwin"), "spare_removed"⟩,
  ⟨"directive_removed", dropName "PcFar", ""⟩,
  ⟨"namespace_alias_removed", dropName "pcs", ""⟩,
  ⟨"namespace_alias_added", addName "pcq", ""⟩,
  ⟨"inline_namespace_bumped", inNamespace "pc_ver" "pc_v2", ""⟩,
  ⟨"inline_namespace_removed", inNamespace "pc_ver" "", ""⟩,
  ⟨"inline_namespace_added", seq [inNamespace "pc_call" "pc_v3", inNamespace "pc_call_text" "pc_v3"], ""⟩,
  ⟨"cell_head_inserted", insertBefore "PcCell" (some "key") (fresh "fresh_key" .long), ""⟩,
  ⟨"cell_middle_inserted", insertBefore "PcCell" (some "len") (fresh "fresh_len" .int), ""⟩,
  ⟨"cell_appended", insertBefore "PcCell" none (fresh "fresh_long" .double), ""⟩,
  ⟨"cell_gap_filled", insertBefore "PcCell" none (fresh "fresh_byte" .char), ""⟩,
  ⟨"middle_gap_filled", insertBefore "PcRec" (some "count") (fresh "fresh_hole" .char), ""⟩,
  ⟨"middle_removed_again", dropField "PcRec" "count", ""⟩,
  ⟨"cell_head_removed", dropField "PcCell" "key", ""⟩,
  ⟨"cell_code_removed", dropField "PcCell" "code", ""⟩,
  ⟨"spare_union_added", insertBefore "PcData" none (fresh "fresh_quarter" .char), ""⟩,
  ⟨"anonymous_added", anonymous (fresh "fresh_az" (.named "short")), ""⟩,
  ⟨"anonymous_removed", dropField "PcAnon" "ay", ""⟩,
  ⟨"anonymous_grew", anonymous (fresh "fresh_aw" .long (some (.lit 2))), ""⟩,
  ⟨"anonymous_named", onField "PcRec" "" ({ · with name := "fresh_name" }), ""⟩,
  ⟨"initializer_changed", onField "PcInfo" "more" ({ · with initial := some 4 }), ""⟩,
  ⟨"initializer_removed", onField "PcInfo" "more" ({ · with initial := none }), ""⟩,
  ⟨"ctor_first", onRec "PcCell" fun c => some { c with ctor := true }, ""⟩,
  ⟨"ctor_first_base", onRec "PcBase" fun c => some { c with ctor := true }, ""⟩,
  ⟨"ctor_inline", onFn "ctor" ({ · with placement := .client }), ""⟩,
  ⟨"ctor_noexcept", onFn "ctor" ({ · with isNoexcept := true }), ""⟩,
  ⟨"ctor_added_again", newMember "PcObj" "PcObj" [number "a", number "b", number "c"] 431 "ctor_three", ""⟩,
  ⟨"dtor_removed", dropFunc "~PcGuard", ""⟩,
  ⟨"dtor_private", onFn "~PcGuard" ({ · with access := .priv }), ""⟩,
  ⟨"dtor_throws", onFn "~PcGuard" ({ · with isNoexcept := false }), ""⟩,
  ⟨"copy_deleted", onFn "guard_copy" ({ · with placement := .deleted }), ""⟩,
  ⟨"move_added", newMember "PcGuard" "PcGuard" [{ name := "o", ty := .rref (.named "PcGuard") }] 0
    "guard_move", ""⟩,
  ⟨"guard_field_public", onField "PcGuard" "secret" ({ · with access := .pub }), ""⟩,
  ⟨"guard_field_const", onField "PcGuard" "guard" ({ · with isConst := true }), ""⟩,
  ⟨"conversion_removed", dropFunc "to_mode", ""⟩,
  ⟨"conversion_explicit", onFn "to_mode" ({ · with isExplicit := true }), ""⟩,
  ⟨"conversion_retyped", onFn "to_mode" ({ · with ret := .named "PcLevel", name := "operator PcLevel" }), ""⟩,
  ⟨"conversion_added", newMember "PcObj" "operator PcCell *" [] 0 "to_cell"
    ({ · with ret := .ptr (.named "PcCell"), constQual := true }), ""⟩,
  ⟨"hold_template", onFn "hold" ({ · with isTemplate := true, placement := .client }), ""⟩,
  ⟨"same_ordinary", onFn "same" ({ · with isTemplate := false, placement := .library }), ""⟩,
  ⟨"method_lost_constexpr", onFn "fixed" ({ · with isConstexpr := false }), ""⟩,
  ⟨"reference_to_value", onFn "at" ({ · with ret := .int }), ""⟩,
  ⟨"quiet_return_retyped", onFn "quiet" ({ · with ret := .double }), ""⟩,
  ⟨"private_method_added_again", newMember "PcObj" "fresh_own" [number "v"] 1 "fresh_own"
    ({ · with access := .priv }), ""⟩,
  ⟨"make_removed", dropFunc "make", ""⟩,
  ⟨"pure_lost", onFunc "must" fun f => some { f with pure := false }, ""⟩,
  ⟨"typedef_removed_again", dropTypedef "PcSameToo", ""⟩,
  ⟨"macro_removed_again", dropMacro "PC_FORM", ""⟩,
  ⟨"static_retyped", onObj "total" ({ · with ty := .named "float", isConst := false, access := .pub }), ""⟩,
  ⟨"static_left_header", onObj "limit" ({ · with constant := none }), ""⟩,
  ⟨"static_private", onObj "total" ({ · with ty := .int, isConst := false, access := .priv }), ""⟩,
  ⟨"static_public", onObj "own_total" ({ · with access := .pub }), ""⟩,
  ⟨"object_renamed", seq [dropObj "pc_old_count", addObj "pc_new_count"], ""⟩,
  ⟨"template_body_changed", onBox ({ · with plus := 1 }), ""⟩,
  ⟨"template_param_retyped", silent, ""⟩,
  ⟨"using_removed_again", dropName "PcOut", ""⟩,
  ⟨"typedef_same_grown", setTypedef "PcSame" .long, ""⟩,
  ⟨"typedef_too_retargeted", setTypedef "PcSameToo" (.named "unsigned"), ""⟩,
  ⟨"macro_plus_changed", setMacro "PC_PLUS" (.call 1 1 2), ""⟩,
  ⟨"enum_enumerator_inserted_again", onItems "PcKind" fun is =>
    some (is.take 2 ++ ("PC_added_too", none) :: is.drop 2), ""⟩,
  ⟨"info_tail_removed", dropField "PcInfo" "more", ""⟩,
  ⟨"template_layout_grown", onBox ({ · with more := true }), ""⟩,
  ⟨"ctor_rec_removed", dropFunc "ctor_rec", ""⟩,
  ⟨"name_return_retyped", onFn "pc_name" ({ · with ret := .double }), ""⟩,
  ⟨"name_param_retyped", onParam "pc_name" "v" ({ · with ty := .double }), ""⟩,
  ⟨"hold_param_retyped", onParam "hold" "v" ({ · with ty := .double }), ""⟩]

/-! ## Outcomes -/

/-- Each line's value and what its code holds, against the release's header. -/
def Release.compiled (r : Release) : List (Option Step) := lines.map fun l => l.2 r

def imports (steps : List (Option Step)) : List Key :=
  (steps.flatMap fun s => (s.map (·.holds ())).getD []).eraseDups

/-- What the old client holds, with the old library's answer to each. -/
def held : List (Key × Answer) :=
  (imports base.compiled).filterMap fun k => (base.provides k).map (k, ·)

def values (r : Release) : List (Option Int) := r.compiled.map fun s => s.map (·.value)

def baseValues : List (Option Int) := values base

def heldTypes : List String :=
  (held.filterMap fun
    | (.extent t, _) | (.place t _, _) => some t
    | _ => none).eraseDups

def Release.layouts (ts : List String) (r : Release) : List (String × Release.Shape) :=
  ts.map fun t => (t, r.shape Release.depth (.named t))

/-- `Release.provides` with the layouts of some types at hand. -/
def Release.library (r : Release) (known : List (String × Release.Shape)) :
    Key → Option Answer :=
  r.answers fun t => (known.lookup t).getD (r.shape Release.depth (.named t))

theorem lookup_computed {β : Type} (f : String → β) (ts : List String) (t : String) :
    ((ts.map fun t => (t, f t)).lookup t).getD (f t) = f t := by
  induction ts with
  | nil => rfl
  | cons x xs ih =>
    simp only [List.map_cons, List.lookup]
    split
    · next h => simp only [beq_iff_eq] at h; rw [h]; rfl
    · exact ih

theorem library_provides (ts : List String) (r : Release) : r.library (r.layouts ts) = r.provides :=
  congrArg r.answers (funext fun t =>
    lookup_computed (fun t => r.shape Release.depth (.named t)) ts t)

/-- A slot that lost its definition breaks; one that got it does not. -/
def kept (library : Key → Option Answer) (k : Key × Answer) : Bool :=
  match k with
  | (.defined _ _, .yes false) | (.writable _, .yes false) => true
  | (key, a) => library key = some a

def outcome (r : Release) : OldClient × Rebuilt :=
  -- Computed once, not for every answer.
  let known := r.layouts heldTypes
  (if held.all fun k => kept (r.library known) k then .keeps else .breaks,
    rebuilt baseValues (values r))

def Edit.alone (e : Edit) : Option Release :=
  if e.after = "" then e.change base
  else (edits.find? (·.name = e.after)).bind fun first => (first.change base).bind e.change

/-- Both edits, in the order of the list, or the one another repairs first.
`none` when the second changes what the first removed. The generator also leaves
out a second edit that overwrites the first (`edits.together`). -/
def together (x y : Edit) : Option Release :=
  if (x.after ≠ "" || y.after ≠ "") && x.after ≠ y.name && y.after ≠ x.name then none
  else if x.after = y.name then (y.change base).bind x.change
  else (x.change base).bind y.change

def code : OldClient × Rebuilt → Char
  | (.keeps, .accepts) => 'a'
  | (.keeps, .differs) => 'd'
  | (.keeps, .rejects) => 'r'
  | (.breaks, .accepts) => 'A'
  | (.breaks, .differs) => 'D'
  | (.breaks, .rejects) => 'R'

end AbiLean.ApiBasis.Pairs
