import AbiLean.ApiBasis.Pairs.Release

/-!
# The release every pair of edits starts from, and its client

The declarations of `abiforge/model/pairs/base.py`, and one line for each use
there. The client's `mixed_*` lines use the same names again, together.
-/
namespace AbiLean.ApiBasis.Pairs

/-- `int (*)(int)`. -/
def hook : Ty := .ptr (.named "int(int)")
def text : Ty := .ptr (.const .char)

private def p (name : String) (ty : Ty) (weight : Int) (default : Option Num := none) : Param :=
  { name, ty, weight, default }

def arguments (c : Num) : List Param :=
  [p "r" (.named "PcRec") 1, p "a" (.named "PcNum") 2, p "k" (.named "PcKind") 3,
   p "p" (.ptr .int) 4, p "b" .int 5, p "c" .int 6 (some c)]

def member (cls name : String) (value : Int) : Fn :=
  { scope := [cls], name, value, member := true }

private def f (name : String) (value : Int) (params : List Param) (id : String := name) : Func :=
  { id, fn := { name, value }, params }
private def m (cls name : String) (value : Int) (params : List Param)
    (id : String := name) : Func := { id, fn := member cls name value, params }
def slot (cls name : String) (value : Int) (params : List Param)
    (id : String := name) : Func := { m cls name value params id with isVirtual := true }

private def v (weight : Int := 1) : Param := p "v" .int weight
private def fld (name : String) (ty : Ty) : Field := { name, ty }

def base : Release where
  macros := [("PC_LEN", .object 6), ("PC_STEP", .object 3), ("PC_GONE", .object 5),
    ("PC_FORM", .object 7), ("PC_TWICE", .call 1 2 0), ("PC_PLUS", .call 1 1 1)]
  enums := [
    { name := "PcKind", items := [("PC_A", some 1), ("PC_B", none), ("PC_C", none)] },
    { name := "PcLevel", items := [("PC_LOW", some 1), ("PC_MID", none), ("PC_TOP", none)] },
    { name := "PcMode", items := [("slow", some 1), ("even", none), ("fast", none)]
      isScoped := true },
    { name := "PcOldKind", items := [("PC_OLD", some 4)] },
    { name := "PcOldLevel", items := [("PC_OLD_LOW", some 4)] },
    { name := "PcOldMode", items := [("off", some 4)], isScoped := true }]
  typedefs := [("PcNum", .int), ("PcSame", .int), ("PcSameToo", .int), ("PcHook", hook),
    ("PcHandle", .ptr (.named "PcOpaque")), ("PcOldHook", hook),
    ("PcLink", .ptr (.named "PcCell"))]
  records := [
    { name := "PcCell"
      fields := [fld "key" .long, fld "code" (.named "short"), fld "sub" (.named "short"),
        fld "len" .int, fld "size" .int, fld "edge" (.named "short")] },
    { name := "PcBase", fields := [fld "base" .int] },
    { name := "PcSide", fields := [fld "side" .int] },
    { name := "PcData", fields := [fld "whole" .int, fld "real" (.named "float")]
      union := true },
    { name := "PcAnon", union := true
      fields := [{ fld "ax" .int with means := "" },
        { fld "ay" (.named "float") with means := "" }] },
    { name := "PcRec", bases := [("PcBase", .pub), ("PcSide", .pub)]
      fields := [fld "id" .int, fld "tag" .char, fld "num" (.named "PcNum"),
        fld "kind" (.named "PcKind"), fld "level" (.named "PcLevel"),
        fld "mode" (.named "PcMode"),
        { fld "text" .char with bound := some (.mac "PC_LEN") }, fld "count" .int,
        { fld "lo" (.named "unsigned") with bits := some 4 },
        { fld "hi" (.named "unsigned") with bits := some 4 },
        fld "cell" (.named "PcCell"), fld "data" (.named "PcData"),
        fld "box" (.named "PcBox<int>"), fld "ratio" (.named "PcData"), fld "odd" .int,
        fld "" (.named "PcAnon"), fld "hook" (.named "PcHook"), fld "last" .long] },
    { name := "PcInfo", fields := [fld "info" .int, { fld "more" .int with initial := some 3 }] },
    { name := "PcSpare", fields := [fld "spare" .int] },
    { name := "PcTab"
      fields := [fld "start" (.named "PcHook"), fld "reserved" (.ptr .void),
        fld "stop" (.named "PcHook"), fld "owner" (.ptr (.named "PcCell"))] },
    { name := "PcOldData", fields := [fld "old_whole" .int, fld "old_real" (.named "float")]
      union := true },
    { name := "PcObj", fields := [fld "seed" .int, fld "rate" .double] },
    { name := "PcGuard"
      fields := [fld "guard" .int, { fld "secret" .int with access := .priv }] }]
  funcs := [
    f "pc_call" 100 (arguments (.mac "PC_STEP")),
    f "pc_call" 200 [p "s" text 1] "pc_call_text",
    f "pc_name" 300 [v],
    f "pc_hook" 310 [p "h" (.named "PcHook") 0, v],
    f "pc_ops" 320 [p "t" (.ptr (.const (.named "PcTab"))) 0],
    f "pc_link" 330 [p "l" (.named "PcLink") 0],
    f "pc_open" 340 [p "h" (.named "PcHandle") 0],
    { f "pc_ver" 350 [p "r" (.named "PcRec") 1, v 2] with
      fn := { name := "pc_ver", value := 350, scope := ["pc_v1"] } },
    { f "pc_flat" 360 [p "r" (.named "PcRec") 1, v 2] with
      fn := { name := "pc_flat", value := 360, scope := ["pcn"] } },
    { f "pc_twice" 0 [v 2] with fn := { name := "pc_twice", placement := .client } },
    { f "pc_plain" 1 [v] with fn := { name := "pc_plain", value := 1, placement := .client } },
    { f "pc_fixed" 370 [] with
      fn := { name := "pc_fixed", value := 370, placement := .client, isConstexpr := true } },
    m "PcObj" "PcObj" 400 [v] "ctor",
    m "PcObj" "PcObj" 410 [p "r" (.named "PcRec") 1, v] "ctor_rec",
    { m "PcObj" "PcObj" 420 [p "s" text 1] "ctor_text" with
      fn := { member "PcObj" "PcObj" 420 with isExplicit := true } },
    m "PcObj" "get" 500 (arguments (.lit 4)),
    { m "PcObj" "get" 510 [p "s" text 1] "get_text" with
      fn := { member "PcObj" "get" 510 with constQual := true } },
    m "PcObj" "hold" 515 [v],
    { m "PcObj" "make" 520 [v] with fn := { member "PcObj" "make" 520 with member := false } },
    { m "PcObj" "quiet" 530 [v] with
      fn := { member "PcObj" "quiet" 530 with isNoexcept := true } },
    { m "PcObj" "near" 540 [v] with
      fn := { member "PcObj" "near" 540 with placement := .client } },
    { m "PcObj" "at" 542 [v] with
      fn := { member "PcObj" "at" 542 with ret := .ref (.const .int) } },
    { m "PcObj" "same" 544 [v] with
      fn := { member "PcObj" "same" 544 with placement := .client, isTemplate := true } },
    { m "PcObj" "fixed" 546 [] with
      fn := { member "PcObj" "fixed" 546 with
        member := false, placement := .client, isConstexpr := true } },
    { m "PcObj" "operator" 2 [] "to_mode" with
      fn := { member "PcObj" "operator" 2 with constQual := true, ret := .named "PcMode" } },
    m "PcObj" "operator+" 550 [v] "plus",
    { m "PcObj" "hidden" 560 [v] with
      fn := { member "PcObj" "hidden" 560 with access := .priv } },
    f "operator-" 570 [p "o" (.ref (.const (.named "PcObj"))) 0, v] "minus",
    f "pc_obj" 580 [p "o" (.named "PcObj") 1, v],
    m "PcGuard" "PcGuard" 0 [] "guard_ctor",
    m "PcGuard" "PcGuard" 0 [p "o" (.ref (.const (.named "PcGuard"))) 0] "guard_copy",
    { m "PcGuard" "~PcGuard" 0 [] with
      fn := { member "PcGuard" "~PcGuard" 0 with ret := .void, isNoexcept := true } },
    f "pc_guard" 590 [p "g" (.named "PcGuard") 1, p "r" (.named "PcRec") 1],
    { slot "PcPure" "must" 592 [v] with pure := true },
    slot "PcPure" "may" 594 [p "r" (.named "PcRec") 1],
    f "pc_pure" 596 [p "s" (.ptr (.named "PcPure")) 0, v],
    slot "PcShape" "area" 600 [p "r" (.named "PcRec") 1, v],
    slot "PcShape" "edge" 610 [v],
    slot "PcShape" "rim" 620 [v],
    m "PcShape" "flat" 630 [v],
    slot "PcShape" "top" 635 [v],
    m "PcRound" "PcRound" 0 [] "round_ctor",
    slot "PcRound" "edge" 610 [v] "round_edge",
    f "pc_draw" 650 [p "s" (.ptr (.named "PcShape")) 0, v]]
  objects := [
    { name := "pc_count", ty := .int }, { name := "pc_rate", ty := .int },
    { name := "pc_old_count", ty := .int }, { name := "pc_pair", ty := .int, count := 2, isConst := true },
    { name := "limit", ty := .int, isConst := true, constant := some 4 },
    { name := "total", ty := .int }, { name := "old_total", ty := .int },
    { name := "own_total", ty := .int, access := .priv }]
  names := ["PcLost", "PcOpaque", "PcOldBox", "pc_max", "pc_min", "PcOldWide", "PcIn", "PcOut",
    "PcFar", "pcs", "as", "pc_peek", "Item"]

/-! ## The client -/

private def int : Arg := { ty := .int }
private def one : List Arg := [int]
private def rec : Arg := { ty := .named "PcRec", lvalue := true }
private def words : Arg := { ty := text }
private def args : List Arg :=
  [rec, int, { ty := .named "PcKind" }, { ty := .ptr .int }, int]

private def has (n : String) : Line := needs fun r => r.names.contains n
private def enumerators (e : String) (ns : List String) (inside : Bool) : Line :=
  both (ns.enum.map fun (i, n) => says fun r =>
    if (r.enum e).any (·.isScoped) && !inside then none
    else (r.enumerator e n).map (· * 10 ^ i))
private def macroValue (n : String) : Line := says fun r =>
  match r.macros.lookup n with | some (.object v _) => some v | _ => none
private def macroCall (n : String) : Line := says fun r =>
  match r.macros.lookup n with
  | some (.call 1 t p) => some (4 * t + p)
  | _ => none

/-- An object of type `t` takes a value of type `u`. -/
private def takes (t u : Ty) : Line := needs fun r => convertible (ranked (r.expand u)) (ranked (r.expand t))

private def readsObject (n : String) (store := false) : Line := fun r =>
  (r.object n).bind fun o =>
    if o.access ≠ .pub || (store && o.isConst) then none
    else some { holds := fun _ => .object n :: if store then [.writable n] else [] }

/-- `virtual` call number `name` of `cls`, through the vtable. -/
private def through (cls name : String) (args : List Arg) : Line := fun r =>
  match (calls (·.named [cls] name) args (some {})) r, r.func name with
  | some s, some f =>
    if f.isVirtual then
      let i := (r.virtuals cls).findIdx (·.id = name)
      -- The callee is found in the table, its contract with it.
      some { s with holds := fun _ => [.slot cls i, .defined cls i] ++ (s.holds ()).filter fun
        | .function _ => false
        | _ => true }
    else some s
  | _, _ => none

/-- The definitions a table emitted by the client names: every virtual function
of `cls` but those the client's own class or the class in between overrides. -/
private def inherits (cls : String) (own : List String) (mid : Option String := none) :
    Line := fun r =>
  let between := (mid.map r.virtuals).getD []
  if mid.any r.final.contains || r.final.contains cls then none else
  let left := (r.virtuals cls).filter fun f =>
    !own.contains f.fn.name && !between.any fun g => r.unscoped g = r.unscoped f
  some { holds := fun _ => .slots cls :: ((left ++ between).filter (!·.pure)).map fun f =>
           .function (r.toFn f).sym }

/-- `T x;`: a class with a pure virtual function left has no objects. -/
private def concrete (cls : String) (own : List String) : Line := needs fun r =>
  (r.virtuals cls).all fun f => !f.pure || own.contains f.fn.name

/-- `int n(int) override`, with no exception specification. -/
private def overrides (cls n : String) : Line := needs fun r =>
  (r.virtuals cls).any fun f =>
    f.fn.name = n && (r.toFn f).params = [.int] && !f.fn.isNoexcept

private def box (arg : Release → Int) : Line := says fun r => some (arg r + r.box.plus)

def lines : List (String × Line) := [
  ("record", both [fun r => some { holds := fun _ => r.whole "PcRec" }, reads "PcRec" ["last"], reads "PcRec" ["id"]]),
  ("members", both ((["id", "tag", "num", "kind", "level", "mode", "count", "lo", "hi", "last",
      "base", "side", "hook"].map fun n => reads "PcRec" [n]) ++
    -- `r.id + r.kind`: an unscoped enum adds as a number.
    [
     needs fun r => !(r.enum "PcKind").any (·.isScoped) && !(r.enum "PcLevel").any (·.isScoped)])),
  ("array", reads "PcRec" ["text"]),
  ("cell", both (["key", "code", "sub", "len", "size", "edge"].map fun n =>
    reads "PcRec" ["cell", n])),
  ("union", both [reads "PcRec" ["data", "whole"], reads "PcRec" ["ratio", "real"]]),
  ("writes", both ([["id"], ["tag"], ["count"], ["last"], ["cell", "len"], ["cell", "edge"]].map
    fun p => reads "PcRec" p (store := true))),
  ("bits", both [reads "PcRec" ["lo"] (store := true), reads "PcRec" ["hi"] (store := true)]),
  -- The client reads what it wrote there itself.
  ("anonymous", needs fun r => (r.find 4 "PcRec" ["ax"]).isSome && (r.find 4 "PcRec" ["ay"]).isSome),
  ("spare", both [needs fun r => (r.find 4 "PcSpare" ["spare"]).isSome ||
    (match r.expand (.named "PcSpare") with
      | .named t => (r.find 4 t ["spare"]).isSome || t = "PcTwin"
      | _ => false)]),
  ("call", free "pc_call" args), ("call_text", free "pc_call" [words]),
  ("name", free "pc_name" one),
  ("hook", both [takes (.named "PcHook") hook, free "pc_hook" [{ ty := .named "PcHook", lvalue := true }, int]]),
  ("old_hook", takes (.named "PcOldHook") hook),
  ("ops", both [takes (.named "PcHook") hook, fun _ => some { holds := fun _ => .extent "PcTab" ::
    [.place "PcTab" ["start"], .place "PcTab" ["stop"]] }, reads "PcTab" ["owner"],
    free "pc_ops" [{ ty := .ptr (.named "PcTab") }]]),
  ("link", both [takes (.named "PcLink") (.ptr (.named "PcCell")),
    free "pc_link" [{ ty := .named "PcLink", lvalue := true }]]),
  ("handle", both [takes (.ptr (.named "PcOpaque")) (.named "PcHandle"),
    free "pc_open" [{ ty := .ptr (.named "PcOpaque"), lvalue := true }]]),
  ("lost", has "PcLost"),
  ("version", free "pc_ver" [rec, int]),
  ("namespace", calls (·.named ["pcn"] "pc_flat") [rec, int]),
  ("inline", both [free "pc_twice" one, free "pc_plain" one]),
  ("constant_call", free "pc_fixed" [] (constant := true)),
  ("macros", both [macroValue "PC_LEN", macroValue "PC_STEP"]),
  ("macro_gone", macroValue "PC_GONE"),
  ("macro_form", says fun r => match r.macros.lookup "PC_FORM" with
    | some (.object v u) => some (if !u && v < 8 then 1 else 0) | _ => none),
  ("macro_call", macroCall "PC_TWICE"), ("macro_plus", macroCall "PC_PLUS"),
  ("enum", enumerators "PcKind" ["PC_A", "PC_B", "PC_C"] false),
  ("enum_fixed", enumerators "PcLevel" ["PC_LOW", "PC_MID", "PC_TOP"] false),
  -- `E::x` names an enumerator of either kind.
  ("enum_class", enumerators "PcMode" ["slow", "even", "fast"] true),
  ("enum_old", enumerators "PcOldKind" ["PC_OLD"] false),
  ("enum_fixed_old", enumerators "PcOldLevel" ["PC_OLD_LOW"] false),
  ("enum_class_old", enumerators "PcOldMode" ["off"] true),
  ("typedef", both (["PcNum", "PcSame", "PcSameToo"].map fun t => takes (.named t) .int)),
  ("old_union", needs fun r => (r.record "PcOldData").isSome || (r.typedefs.lookup "PcOldData").isSome),
  ("ctor", both [construct "PcObj" one, fun r => some { holds := fun _ => r.whole "PcObj" }]),
  ("ctor_convert", construct "PcObj" one true),
  ("ctor_rec", construct "PcObj" [rec, int]), ("ctor_text", construct "PcObj" [words]),
  ("by_value", free "pc_obj" [{ ty := .named "PcObj", lvalue := true }, int]),
  ("method", method "PcObj" "get" args),
  ("method_text", method "PcObj" "get" [words] { isConst := true }),
  ("method_hold", method "PcObj" "hold" one),
  ("method_static", calls (·.named ["PcObj"] "make") one),
  ("method_quiet", both [method "PcObj" "quiet" one, says fun r =>
    (r.func "quiet").map fun f => if f.fn.isNoexcept then 1 else 0]),
  ("method_inline", method "PcObj" "near" one),
  ("method_reference", method "PcObj" "at" one),
  ("method_template", method "PcObj" "same" one),
  ("method_constant", calls (·.named ["PcObj"] "fixed") [] (constant := true)),
  ("conversion", calls (fun r => ((r.funcs.filter fun f =>
      f.id = "to_mode" && !f.fn.isExplicit).map r.toFn)) [] (some {}) (.named "PcMode")),
  ("operator", fun r =>
    -- The object is the first operand of a member and of a free function alike.
    let member := (r.named ["PcObj"] "operator+").filterMap fun g =>
      (viable (some {}) one g).map (·, g)
    let free := (r.named [] "operator+").filterMap fun g =>
      (viable none ({ ty := .named "PcObj", lvalue := true } :: one) g).map fun x => (x.drop 1, g)
    (unique better (member ++ free)).map fun (_, g) =>
      { value := g.value, holds := fun _ => [.function g.sym] }),
  ("operator_free", free "operator-" [{ ty := .named "PcObj", lvalue := true }, int]),
  ("friend", has "pc_peek"), ("member_template", has "as"), ("nested", has "Item"),
  ("guard", both [construct "PcGuard" [], reads "PcGuard" ["guard"] (store := true),
    construct "PcGuard" [{ ty := .named "PcGuard", lvalue := true }],
    fun r => match r.func "~PcGuard" with
      | none => some { value := 1 }
      | some f => if f.fn.access ≠ .pub then none else
        some { value := if f.fn.isNoexcept then 1 else 0, holds := fun _ => [.function (r.toFn f).sym] },
    free "pc_guard" [{ ty := .named "PcGuard", lvalue := true }, rec]]),
  ("pure", both [overrides "PcPure" "must", concrete "PcPure" ["must"],
    inherits "PcPure" ["must"], through "PcPure" "may" [rec],
    free "pc_pure" [{ ty := .ptr (.named "PcPure") }, int]]),
  ("virtual", both [concrete "PcShape" [], construct "PcRound" [],
    through "PcShape" "area" [rec, int], through "PcShape" "edge" one]),
  ("virtual_more", both [concrete "PcShape" [], fun _ => some { holds := fun _ => [.slots "PcShape"] },
    through "PcShape" "rim" one, through "PcShape" "top" one, method "PcShape" "flat" one]),
  ("derived", both [overrides "PcShape" "rim", concrete "PcShape" ["rim"],
    inherits "PcShape" ["rim"], inherits "PcShape" [] (some "PcRound"),
    free "pc_draw" [{ ty := .ptr (.named "PcShape") }, int], method "PcShape" "area" [rec, int]]),
  ("object", both [readsObject "pc_count" true, readsObject "pc_rate"]),
  ("object_old", readsObject "pc_old_count"), ("object_pair", readsObject "pc_pair"),
  ("static_const", says fun r => (r.object "limit").bind (·.constant)),
  ("static_member", readsObject "total" true), ("static_old", readsObject "old_total"),
  ("box", both [reads "PcRec" ["box"] ["box", "v"], needs (·.box.first), box (·.box.arg)]),
  ("box_pointer", says fun r => some (if r.box.pointers then 9 else r.box.arg + r.box.plus)),
  ("box_old", has "PcOldBox"), ("function_template", has "pc_max"),
  ("function_template_old", has "pc_min"),
  ("alias", box (·.box.wide)), ("alias_old", both [has "PcOldWide", box fun _ => 3]),
  ("using_far", has "PcOut"), ("using", has "PcIn"), ("using_directive", has "PcFar"),
  ("namespace_alias", has "pcs"),
  ("aggregate", fun r => (r.record "PcCell").bind fun c =>
    -- [dcl.init.aggr]: member by member, and no constructor may be declared.
    if c.ctor || c.fields.length < 6 then none else
    let at' := fun n => ((c.fields.findIdx (·.means = n) + 1 : Nat) : Int)
    if c.fields.all (·.name ≠ "") then some { value := at' "key" * 9 + at' "len" } else none),
  ("info", both [reads "PcInfo" ["info"], reads "PcInfo" ["more"],
    fun r => some { holds := fun _ => r.whole "PcInfo" },
    -- `PcInfo i{}`: a member without an initializer of its own is zero.
    says fun r => (r.find 4 "PcInfo" ["more"]).map fun f => f.initial.getD 0])]

end AbiLean.ApiBasis.Pairs
