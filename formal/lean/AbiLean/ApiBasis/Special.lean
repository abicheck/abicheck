import AbiLean.ApiBasis.ClassRules

/-!
# Constructors, destructors, assignment, conversions and operators

One edit per class of `special_member` and `operator_function`, on the
declarations `abiforge/model/api_basis/special.py` compiles. The operators of
other seeds that generate a class come with their own declarations.
-/
namespace AbiLean.ApiBasis.Special

/-! ## Declarations -/

private def ctor (c : String) (ps : List Ty) (v : Int := 0) : Member :=
  { role := .ctor, fn := { scope := [c], name := c, params := ps, ret := .void, member := true, value := v } }

/-- A destructor is `noexcept` unless it says otherwise ([except.spec]/8). -/
private def dtor (c : String) : Member :=
  { role := .dtor
    fn := { scope := [c], name := "~" ++ c, ret := .void, member := true, isNoexcept := true } }

private def assign (c : String) : Member :=
  { role := .assign
    fn := { scope := [c], name := "operator=", params := [.ref (.const (.named c))]
            ret := .ref (.named c), member := true } }

private def conversion (c : String) (to : Ty) (v : Int) : Member :=
  { role := .convert
    fn := { scope := [c], name := "operator", ret := to, member := true, constQual := true
            value := v } }

private def method (c n : String) (ps : List Ty) (ret : Ty) (v : Int) : Member :=
  { role := .method, fn := { scope := [c], name := n, params := ps, ret, member := true, value := v } }

private def const (m : Member) : Member := { m with fn := { m.fn with constQual := true } }
private def static (m : Member) : Member := { m with fn := { m.fn with member := false } }
private def inClass (m : Member) : Member := { m with fn := { m.fn with placement := .client } }
private def deleted (m : Member) : Member := { m with fn := { m.fn with placement := .deleted } }
private def priv (m : Member) : Member := { m with fn := { m.fn with access := .priv } }
private def explicit (m : Member) (b := true) : Member := { m with fn := { m.fn with isExplicit := b } }
private def nothrow (m : Member) (b := true) : Member := { m with fn := { m.fn with isNoexcept := b } }
private def defaulted (m : Member) : Member := { inClass m with origin := .defaulted }
private def copyCtor (c : String) : Member := ctor c [.ref (.const (.named c))]
private def moveCtor (c : String) : Member := ctor c [.rref (.named c)]

private def ints (n : Nat) : List Arg := List.replicate n { ty := .int }
private def text : Arg := { ty := .ptr (.const .char) }
private def at_ (c : String) : Arg := { ty := .named c, lvalue := true }
private def out (c : String) : Arg := { ty := .named c }

private def cls (n : String) (fields : List Ty) (ms : List Member) : Class :=
  { name := n, members := ms, fields := fields.map ({ ty := · }) }

/-! ## Constructors -/

private def timer (ms : List Member) : Header :=
  { classes := [cls "SpTimer" [.int] (const (method "SpTimer" "left" [] .int 4) :: ms)] }
private def ms1 := ctor "SpTimer" [.int]
private def useTimer : List Expr := [.var "SpTimer" .direct (ints 1), .method "SpTimer" "left" []]

private def conn (ms : List Member) : Header :=
  { classes := [cls "SpConn" [.int] (ctor "SpConn" [.int] :: ms)] }

private def span (ms : List Member) : Header :=
  { classes := [cls "SpSpan" [.int, .int] ms]
    free := [{ name := "sp_width", params := [.named "SpSpan"], value := 5 }] }

private def clock (m : Member) : Header := { classes := [cls "SpClock" [.int] [m]] }
private def guard (m : Member) : Header := { classes := [cls "SpGuard" [.int] [m]] }
private def opts (m : Member) : Header := { classes := [cls "SpOpts" [.int] [m]] }
private def conf (ms : List Member) : Header :=
  { classes := [cls "SpConf" [.int] (explicit (ctor "SpConf" [.int]) :: ms)] }

private def fill (ms : List Member) : Header :=
  { classes := [cls "SpFill" [.int] (ctor "SpFill" [.int, .int] 12 :: ms)] }

private def oneArg (c : String) (ms : List Member) : Header := { classes := [cls c [.int] ms] }

/-- `explicit(sizeof(T) > limit) NmEx(T)`, instantiated for `int`. -/
private def nmEx (limit : Nat) : Header :=
  oneArg "NmEx<int>" [explicit (inClass (ctor "NmEx<int>" [.int])) (4 > limit)]

private def ctorEdits : List ClassEdit := [
  ⟨"ctor_overload_added", "ctor_overload_added_beside", timer [ms1],
    timer [ms1, ctor "SpTimer" [.int, .int]], useTimer⟩,
  ⟨"ctor_overload_added", "converting_ctor_overload_added", oneArg "CO" [ctor "CO" [.int]],
    oneArg "CO" [ctor "CO" [.int], ctor "CO" [.long]], [.var "CO" .direct (ints 1)]⟩,
  ⟨"ctor_first_added", "ctor_first_declared", span [],
    span [explicit (ctor "SpSpan" [.int])],
    [.var "SpSpan" .copyList (ints 2), .call "sp_width" [at_ "SpSpan"]]⟩,
  ⟨"ctor_first_added", "ctor_first_default_declared", span [], span [ctor "SpSpan" []],
    [.var "SpSpan" .copyList (ints 2), .call "sp_width" [at_ "SpSpan"]]⟩,
  ⟨"ctor_removed", "ctor_dropped", conn [ctor "SpConn" [.ptr (.const .char)]], conn [],
    [.var "SpConn" .direct (ints 1), .var "SpConn" .direct [text]]⟩,
  ⟨"ctor_param_added", "ctor_param_required", timer [ms1],
    timer [ctor "SpTimer" [.int, .int]], useTimer⟩,
  ⟨"ctor_param_added_defaulted", "ctor_param_defaulted", timer [ms1],
    timer [{ ms1 with fn := { ms1.fn with params := [.int, .int], defaults := [0] } }], useTimer⟩,
  ⟨"ctor_param_retyped", "ctor_param_widened", timer [ms1], timer [ctor "SpTimer" [.long]],
    useTimer⟩,
  ⟨"ctor_access_narrowed", "ctor_made_private", timer [ms1], timer [priv ms1], useTimer⟩,
  ⟨"ctor_became_inline", "ctor_moved_inline", timer [ms1], timer [inClass ms1], useTimer⟩,
  ⟨"ctor_became_out_of_line", "ctor_moved_out_of_line", clock (inClass (ctor "SpClock" [.int])),
    clock (ctor "SpClock" [.int]), [.var "SpClock" .direct (ints 1)]⟩,
  ⟨"ctor_defaulted", "ctor_defaulted_in_class", opts (ctor "SpOpts" []),
    opts (defaulted (ctor "SpOpts" [])), [.var "SpOpts" .direct []]⟩,
  ⟨"ctor_noexcept_change", "ctor_noexcept_gained", timer [ms1], timer [nothrow ms1], useTimer⟩,
  ⟨"ctor_noexcept_change", "ctor_noexcept_dropped", guard (nothrow (ctor "SpGuard" [.int])),
    guard (ctor "SpGuard" [.int]),
    [.var "SpGuard" .direct (ints 1), .noexceptOf "SpGuard" (ints 1)]⟩,
  ⟨"ctor_text_only", "ctor_param_respelled", timer [ms1],
    { timer [ctor "SpTimer" [.named "Ms"]] with typedefs := [("Ms", .int)] }, useTimer⟩,
  ⟨"ctor_text_only", "ctor_param_renamed",
    timer [{ ms1 with fn := { ms1.fn with paramNames := ["ms"] } }],
    timer [{ ms1 with fn := { ms1.fn with paramNames := ["millis"] } }], useTimer⟩,
  ⟨"explicit_added", "ctor_explicit_added", oneArg "Gadget" [ctor "Gadget" [.long]],
    oneArg "Gadget" [explicit (ctor "Gadget" [.long])], [.var "Gadget" .copy [{ ty := .long }]]⟩,
  ⟨"explicit_added", "explicit_condition_tightened", nmEx 4, nmEx 2,
    [.var "NmEx<int>" .direct (ints 1), .var "NmEx<int>" .copy (ints 1)]⟩,
  ⟨"explicit_removed", "ctor_explicit_removed",
    oneArg "Widget" [ctor "Widget" [], explicit (ctor "Widget" [.int]), dtor "Widget"],
    oneArg "Widget" [ctor "Widget" [], ctor "Widget" [.int], dtor "Widget"],
    [.var "Widget" .direct (ints 1), .derived "Widget" []]⟩,
  ⟨"initializer_list_ctor_added", "ctor_initializer_list_added", fill [],
    fill [{ ctor "SpFill" [.named "std::initializer_list<int>"] 7 with list := some .int }],
    [.var "SpFill" .list (ints 2)]⟩,
  ⟨"default_ctor_lost", "ctor_default_withdrawn", conf [inClass (ctor "SpConf" [])], conf [],
    [.var "SpConf" .direct []]⟩,
  ⟨"default_ctor_lost", "ctor_default_deleted", opts (ctor "SpOpts" []),
    opts (deleted (ctor "SpOpts" [])), [.var "SpOpts" .direct []]⟩]

/-! ## Copy, move, assignment and destruction -/

private def lease (ms : List Member) : Header := oneArg "SpLease" (explicit (ctor "SpLease" [.int]) :: ms)

private def name (ms : List Member) : Header := oneArg "SpName" (ctor "SpName" [.int] :: ms)
private def useName : List Expr :=
  [.var "SpName" .direct (ints 1), .var "SpName" .copy [at_ "SpName"],
    .assign "SpName" (at_ "SpName"), .var "SpName" .direct [out "SpName"]]

private def pair (ms : List Member) : Header :=
  { classes := [cls "SpPair" [.int, .int] (ctor "SpPair" [.int, .int] :: ms)]
    free := [{ name := "sp_total", params := [.named "SpPair"], value := 7 }] }

private def owner (ms : List Member) : Header := oneArg "SpOwner" (explicit (ctor "SpOwner" [.int]) :: ms)

private def cell (ms : List Member) : Header :=
  { classes := [cls "SpCell" [.int] (ctor "SpCell" [.int] :: ms)]
    free := [{ name := "sp_read", params := [.named "SpCell"], value := 8 }] }
private def useCell : List Expr :=
  [.var "SpCell" .direct (ints 1), .assign "SpCell" (at_ "SpCell"), .call "sp_read" [at_ "SpCell"]]

private def token (ms : List Member) : Header :=
  { classes := [cls "SpToken" [.int] ms]
    free := [{ name := "sp_spend", params := [.named "SpToken"], value := 4 }] }
private def badge (ms : List Member) : Header :=
  { classes := [cls "SpBadge" [.int] ms]
    free := [{ name := "sp_show", params := [.ref (.const (.named "SpBadge"))], value := 4 }] }
private def file (ms : List Member) : Header := oneArg "SpFile" (explicit (ctor "SpFile" [.int]) :: ms)
private def useFile : List Expr := [.var "SpFile" .direct (ints 1)]

/-- `struct NmMv { NmMvPart part; }`: the part's members are the library's. -/
private def mover (ms : List Member) : Header :=
  { classes := [
      cls "NmMvPart" [.int]
        [ctor "NmMvPart" [], copyCtor "NmMvPart", moveCtor "NmMvPart", dtor "NmMvPart"],
      { name := "NmMv", members := ms, parts := ["NmMvPart"] }] }

private def nmDt (d : Member) : Header := oneArg "NmDt" [ctor "NmDt" [], d]

private def copyEdits : List ClassEdit := [
  ⟨"copy_deleted", "copy_ctor_deleted", lease [], lease [deleted (copyCtor "SpLease")],
    [.var "SpLease" .direct (ints 1), .var "SpLease" .copy [at_ "SpLease"]]⟩,
  ⟨"copy_deleted", "copy_ctor_definition_deleted", name [copyCtor "SpName", assign "SpName"],
    name [deleted (copyCtor "SpName"), assign "SpName"], useName⟩,
  ⟨"copy_made_nontrivial", "copy_ctor_made_user_provided", pair [], pair [copyCtor "SpPair"],
    [.var "SpPair" .direct (ints 2), .call "sp_total" [at_ "SpPair"]]⟩,
  ⟨"move_added", "move_ctor_added", name [copyCtor "SpName", assign "SpName"],
    name [copyCtor "SpName", nothrow (moveCtor "SpName"), assign "SpName"], useName⟩,
  ⟨"move_removed", "move_ctor_dropped", owner [moveCtor "SpOwner"], owner [],
    [.var "SpOwner" .direct (ints 1), .var "SpOwner" .direct [out "SpOwner"]]⟩,
  ⟨"move_removed", "destructor_declared_beside_implicit_copy", mover [],
    mover [inClass (dtor "NmMv")], [.var "NmMv" .direct [], .var "NmMv" .direct [out "NmMv"]]⟩,
  ⟨"assignment_added", "assignment_user_provided", cell [], cell [assign "SpCell"], useCell⟩,
  ⟨"assignment_removed", "assignment_deleted", cell [], cell [deleted (assign "SpCell")], useCell⟩,
  ⟨"assignment_removed", "assignment_made_private", name [copyCtor "SpName", assign "SpName"],
    name [copyCtor "SpName", priv (assign "SpName")], useName⟩,
  ⟨"dtor_added", "dtor_added_by_value", token [], token [dtor "SpToken"],
    [.var "SpToken" .copyList (ints 1), .call "sp_spend" [at_ "SpToken"]]⟩,
  ⟨"dtor_added", "dtor_added_by_reference", badge [], badge [dtor "SpBadge"],
    [.var "SpBadge" .copyList (ints 1), .call "sp_show" [at_ "SpBadge"]]⟩,
  ⟨"dtor_removed", "dtor_dropped", file [dtor "SpFile"], file [], useFile⟩,
  ⟨"dtor_access_narrowed", "dtor_made_private", file [dtor "SpFile"], file [priv (dtor "SpFile")],
    useFile⟩,
  ⟨"dtor_exception_spec_change", "destructor_became_throwing", nmDt (dtor "NmDt"),
    nmDt (nothrow (dtor "NmDt") false), [.var "NmDt" .direct [], .noexceptEnd "NmDt"]⟩]

/-! ## Conversion functions -/

private def cents (ms : List Member) : Header :=
  oneArg "SpCents" (explicit (ctor "SpCents" [.int]) :: const (method "SpCents" "raw" [] .int 25) :: ms)
private def meter (ms : List Member) : Header :=
  oneArg "SpMeter" (explicit (ctor "SpMeter" [.int]) :: ms)
private def useMeter : List Expr := [.var "SpMeter" .direct (ints 1), .convert "SpMeter" .int]

private def conversionEdits : List ClassEdit := [
  ⟨"conversion_added", "conversion_operator_added", cents [], cents [conversion "SpCents" .int 25],
    [.var "SpCents" .direct (ints 1), .method "SpCents" "raw" []]⟩,
  ⟨"conversion_removed", "conversion_operator_dropped", meter [conversion "SpMeter" .int 12],
    meter [], useMeter⟩,
  ⟨"conversion_retyped", "conversion_operator_retyped", meter [conversion "SpMeter" .int 12],
    meter [conversion "SpMeter" .long 12], useMeter⟩,
  ⟨"conversion_explicit_added", "conversion_operator_made_explicit",
    meter [conversion "SpMeter" .int 12], meter [explicit (conversion "SpMeter" .int 12)], useMeter⟩]

/-! ## Operators -/

private def onPair (c n : String) (ret : Ty) (v : Int) : Fn :=
  { name := n, params := [.ref (.const (.named c)), .ref (.const (.named c))], ret, value := v }
private def onOther (c n : String) (v : Int) : Member :=
  const (method c n [.ref (.const (.named c))] .bool v)

private def vec (fs : List Fn) : Header := { classes := [cls "SpVec" [.int, .int] []], free := fs }
private def plus := onPair "SpVec" "operator+" (.named "SpVec") 4
private def minus := onPair "SpVec" "operator-" (.named "SpVec") 2
private def useVec : List Expr :=
  [.operate "operator+" "SpVec" [at_ "SpVec"], .operate "operator-" "SpVec" [at_ "SpVec"]]

private def iter (ms : List Member) : Header :=
  oneArg "SpIter" (explicit (ctor "SpIter" [.int]) ::
    const (method "SpIter" "operator*" [] .int 7) :: ms)
private def step (op : String) := method "SpIter" op [] (.ref (.named "SpIter")) 0
private def useIter : List Expr :=
  [.var "SpIter" .direct (ints 1), .operate "operator++" "SpIter", .operate "operator*" "SpIter"]

private def useEqual (c : String) : List Expr :=
  [.var c .copyList (ints 1), .operate "operator==" c [at_ c]]
private def equality (c : String) (ms : List Member) (fs : List Fn) : Header :=
  { classes := [cls c [.int] ms], free := fs }

private def version (ms : List Member) : Header :=
  { classes := [cls "SpVersion" [.int, .int] ms], cxx20 := true }

private def node (ms : List Member) : Header :=
  { classes := [cls "SpNode" [.int] (explicit (ctor "SpNode" [.int]) :: ms)]
    free := [{ name := "sp_visit", params := [.ptr (.const (.named "SpNode"))], value := 7 }] }

/-- `nm_cks` allocates the array the client frees; the class's inline
allocation functions forward to the library's `nm_take` and `nm_free`. -/
private def cookies (sized : List Ty) : Header :=
  { classes := [cls "NmCk" [.int]
      [inClass (static (method "NmCk" "operator new[]" [.long] (.ptr .void) 0)),
        inClass (static (method "NmCk" "operator delete[]" (.ptr .void :: sized) .void 0))]]
    free := [{ name := "nm_cks", params := [.int], ret := .ptr (.named "NmCk"), value := 2 },
      { name := "nm_freed", value := 10 }]
    arrays := ["nm_cks"] }

private def operatorEdits : List ClassEdit := [
  ⟨"operator_added", "free_operator_added", vec [plus, minus],
    vec [plus, minus, onPair "SpVec" "operator==" .bool 1], useVec⟩,
  ⟨"operator_removed", "free_operator_dropped", vec [plus, minus], vec [plus], useVec⟩,
  ⟨"member_operator_added", "member_operator_added_beside", iter [step "operator++"],
    iter [step "operator++", step "operator--"], useIter⟩,
  ⟨"member_operator_removed", "member_operator_dropped", iter [step "operator++"], iter [], useIter⟩,
  ⟨"member_became_free", "member_operator_freed",
    equality "SpTag" [onOther "SpTag" "operator==" 5] [],
    equality "SpTag" [] [onPair "SpTag" "operator==" .bool 5], useEqual "SpTag"⟩,
  ⟨"free_became_member", "free_operator_made_member",
    equality "SpKey" [] [onPair "SpKey" "operator==" .bool 6],
    equality "SpKey" [onOther "SpKey" "operator==" 6] [], useEqual "SpKey"⟩,
  ⟨"comparison_from_spaceship", "relational_became_spaceship",
    version [onOther "SpVersion" "operator<" 1, onOther "SpVersion" "operator>" 1],
    version [inClass (onOther "SpVersion" "operator<=>" 1)],
    [.var "SpVersion" .copyList (ints 2), .operate "operator<" "SpVersion" [at_ "SpVersion"],
      .operate "operator>" "SpVersion" [at_ "SpVersion"]]⟩,
  ⟨"allocation_function_change", "class_allocator_added", node [],
    node [static (method "SpNode" "operator new" [.long] (.ptr .void) 0),
      static (method "SpNode" "operator delete" [.ptr .void] .void 0)],
    [.heap "SpNode" (ints 1), .call "sp_visit" [{ ty := .ptr (.named "SpNode") }]]⟩,
  ⟨"allocation_function_change", "array_delete_takes_size", cookies [], cookies [.long],
    [.freeArray "nm_cks" (ints 1), .call "nm_freed" []]⟩]

/-! ## The rows -/

private def under (construct : String) (es : List ClassEdit) : List ClassEdit :=
  es.map fun e => { e with cls := construct ++ "/" ++ e.cls }

def edits : List ClassEdit :=
  under "special_member" (ctorEdits ++ copyEdits ++ conversionEdits) ++
    under "operator_function" operatorEdits

def rows : List Row := edits.map ClassEdit.row

/-- Every old source compiles, links and runs against the old release. -/
theorem old_side_valid : edits.all ClassEdit.wellFormed = true := by decide +kernel

end AbiLean.ApiBasis.Special
