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
/-- `Num get(Num v);` -/
private def written := { m "MeCalc" "get" [.named "Num"] 10 with ret := .named "Num" }
private def put := { m "MeCalc" "put" [.int, .int] 20 with defaults := [5] }
private def mix := m "MeCalc" "mix" [.int] 30
private def mixText := m "MeCalc" "mix" [.ptr (.const .char)] 40
private def inl := { m "MeInl" "twice" [.int] 50 with placement := .client }
private def tmpl := { m "MeTmp" "same" [.int] 60 with placement := .client, isTemplate := true }

/-- `f<A>(args)`: a name with a template argument list names only templates
([temp.arg.explicit]), so ordinary functions are not candidates. -/
def templates (fs : List Fn) : List Fn := fs.filter (·.isTemplate)

structure Edit extends FnEdit where
  /-- The calls that spell their template arguments. -/
  explicit : List Use := []

def Edit.needs (e : Edit) : List (Sym × Contract) :=
  imports e.old e.uses ++ imports (templates e.old) e.explicit

/-- The results of the client's uses against the declarations `fs`. -/
def Edit.results (e : Edit) (fs : List Fn) : List (Option Int) :=
  e.uses.map (evaluate fs) ++ e.explicit.map (evaluate (templates fs))

def Edit.row (e : Edit) : Row :=
  { cls := e.cls, edit := e.edit
    old := oldClient e.needs (exports e.after)
    rebuilt := rebuilt (e.results e.old) (e.results e.after) }

/-- The old source is a valid client of the old release. -/
def Edit.wellFormed (e : Edit) : Bool :=
  !(e.uses.isEmpty && e.explicit.isEmpty) && (e.results e.old).all Option.isSome &&
    decide (oldClient e.needs (exports e.old) = .keeps)

private def one (cls edit : String) (old : Fn) (new : List Fn) (uses : List Use)
    (explicit : List Use := []) : Edit :=
  { cls := "method/" ++ cls, edit, old := [old], new, uses, explicit }

private def useGet := [call "MeCalc" "get" [int]]

def edits : List Edit := [
  one "method_added" "method_added_beside" get [get, m "MeCalc" "extra" [.int] 1] useGet,
  one "method_removed" "method_dropped" get [] useGet,
  one "method_renamed" "method_renamed_plain" get [{ get with name := "fetch" }] useGet,
  one "nonpublic_method_added" "method_private_added" get
    [get, { m "MeCalc" "hidden" [.int] 1 with access := .priv }] useGet,
  one "nonpublic_method_added" "method_private_overload_added" get
    [get, { m "MeCalc" "get" [.double] 1 with access := .priv }]
    [call "MeCalc" "get" [{ ty := .double }]],
  { cls := "method/nonpublic_method_removed", edit := "method_private_dropped"
    old := [m "MePriv" "open" [.int] 5, { m "MePriv" "hidden" [.int] 5 with access := .priv }]
    new := [m "MePriv" "open" [.int] 5]
    uses := [call "MePriv" "open" [int]] },
  one "overload_added" "method_overload_added" get
    [get, m "MeCalc" "get" [.int, .int] 11] useGet,
  one "overload_added" "deleted_overload_added" get
    [get, { m "MeCalc" "get" [.char] 0 with placement := .deleted }]
    [call "MeCalc" "get" [{ ty := .char }]],
  one "overload_added" "method_overload_added_tied" get
    [get, { m "MeCalc" "get" [.int, .int] 11 with defaults := [1] }] useGet,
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
  one "return_cv_ref_change" "method_return_reference_to_pointer"
    { m "MeRef" "at" [.int] 10 with ret := .ref (.const .int) }
    [{ m "MeRef" "at" [.int] 10 with ret := .ptr (.const .int) }] [call "MeRef" "at" [int]],
  one "return_cv_ref_change" "method_return_object_const"
    { m "MeObj" "make" [.int] 10 with ret := .named "MeVal" }
    [{ m "MeObj" "make" [.int] 10 with ret := .const (.named "MeVal") }]
    [.call ["MeObj"] "make" [int] (some {}) (resultTo := .rref (.named "MeVal"))],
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
  one "noexcept_removed" "member_noexcept_removed" { get with isNoexcept := true } [get] useGet,
  one "noexcept_removed" "method_noexcept_dropped" { get with isNoexcept := true } [get]
    [call "MeCalc" "get" [int], .noexceptOf ["MeCalc"] "get" [int] (some {})],
  one "became_inline" "method_became_inline" get [{ get with placement := .client }] useGet,
  one "became_out_of_line" "method_became_out_of_line" inl [{ inl with placement := .library }]
    [call "MeInl" "twice" [int]],
  one "became_template" "method_became_template" get
    [{ get with isTemplate := true, placement := .client }] useGet,
  one "lost_template" "method_lost_template" tmpl
    [{ tmpl with isTemplate := false, placement := .library }] [call "MeTmp" "same" [int]]
    [call "MeTmp" "same" [int]],
  one "deleted" "method_deleted" get [{ get with placement := .deleted }] useGet,
  { one "declaration_text_only" "method_type_respelled" get [written] useGet with
    typedefs := [("Num", .int)] },
  one "constexpr_change" "method_constexpr_removed" { inl with isConstexpr := true } [inl]
    [.call ["MeInl"] "twice" [int] (some {}) (constant := true)]
]

def rows : List Row := edits.map Edit.row

/-- Every old source compiles, links and runs against the old release. -/
theorem old_side_valid : edits.all Edit.wellFormed = true := by decide +kernel

/-- The same text beside an alias of another type is another declaration. -/
theorem respelling_needs_the_alias :
    oldClient (imports [get] useGet) (exports [written.expand [("Num", .long)]]) = .breaks := by
  decide +kernel

/-! ## Edits of a member function, for every declaration

`bound f g` is the outcome for a client that imports `f` when `g` replaces it.
The rows above use one declaration each; these hold for all of them. -/

abbrev bound (f g : Fn) : OldClient := oldClient [(f.sym, f.contract)] (exports [g])

variable (f : Fn) (placed : f.placement = .library)

section
include placed

/-- An edit of what neither the name nor the call records keeps old clients:
access, `noexcept`, `explicit`, `constexpr`, default arguments, parameter
names, and another spelling of the same types. -/
theorem unrecorded_edit_keeps (a : Access) (n e c : Bool) (d : List Int)
    (names : List String) (v : Int) :
    bound f { f with access := a, isNoexcept := n, isExplicit := e, isConstexpr := c
                     defaults := d, paramNames := names, value := v } = .keeps :=
  same_symbol_and_contract_keeps f _ placed rfl rfl

/-- A result of another class of register breaks: the name of an ordinary
function does not hold the return type, so the old call binds and reads the
wrong place. -/
theorem return_class_change_breaks (t : Ty) (plain : f.isTemplate = false)
    (ne : t.slot ≠ f.ret.slot) : bound f { f with ret := t } = .breaks :=
  same_symbol_other_contract_breaks f _ placed (return_not_mangled f t plain)
    (return_class_changes_contract f t ne)

/-- A result that comes back in the same place keeps old clients. -/
theorem return_same_class_keeps (t : Ty) (plain : f.isTemplate = false)
    (eq : t.slot = f.ret.slot) : bound f { f with ret := t } = .keeps :=
  same_symbol_and_contract_keeps f _ placed (return_not_mangled f t plain)
    (by simp [Fn.contract, eq])

/-- So a result that changes between `T &`, `T &&` and `T *` keeps them. -/
theorem return_reference_pointer_keeps (t u : Ty) (plain : f.isTemplate = false)
    (was : f.ret.slot = .pointer) (r : Ty) (is : r ∈ [Ty.ref t, .rref t, .ptr u]) :
    bound f { f with ret := r } = .keeps :=
  return_same_class_keeps f placed r plain (by
    simp only [List.mem_cons, List.not_mem_nil, or_false] at is
    rcases is with h | h | h <;> simp [h, Ty.slot, was])

/-- And `const` on the result itself, which a rebuilt client can notice. -/
theorem return_const_keeps (plain : f.isTemplate = false) :
    bound f { f with ret := .const f.ret } = .keeps :=
  return_same_class_keeps f placed _ plain rfl

/-- `static` added or removed breaks: the name stays, the object pointer moves
every argument. -/
theorem static_change_breaks : bound f { f with member := !f.member } = .breaks :=
  same_symbol_other_contract_breaks f _ placed rfl (static_changes_contract f)

/-- `const` on a by-value parameter keeps old clients. -/
theorem parameter_const_keeps (t : Ty) (rest : List Ty) (h : t.param = t)
    (ps : f.params = t :: rest) :
    bound f { f with params := .const t :: rest } = .keeps := by
  refine same_symbol_and_contract_keeps f _ placed ?_ rfl
  have := parameter_const_not_mangled f t rest h
  rw [this]; cases f; simp_all [Fn.sym]

/-- A parameter written through an alias of its own type keeps old clients,
whatever else the header declares. -/
theorem respelled_parameter_keeps (aliases : List (String × Ty)) (n : String) (t : Ty)
    (ps : f.params = [t]) (is : aliases.lookup n = some t) :
    bound f { f with params := [Ty.named n].map (Ty.expand aliases) } = .keeps := by
  refine same_symbol_and_contract_keeps f _ placed ?_ rfl
  simp [Fn.sym, ps, Ty.expand, is]

end

/-- A parameter whose alias now names another type breaks old clients, although the
header's text did not change. -/
theorem retargeted_alias_breaks (before after : List (String × Ty)) (n : String) (t u : Ty)
    (ps : f.params = [Ty.named n].map (Ty.expand before)) (was : before.lookup n = some t)
    (is : after.lookup n = some u) (ne : u.param ≠ t.param) :
    bound f { f with params := [Ty.named n].map (Ty.expand after) } = .breaks :=
  other_symbol_breaks f _ (by simp [Fn.sym, ps, Ty.expand, was, is, ne])

/-- Adding, removing or retyping a parameter breaks, a defaulted one too. -/
theorem parameter_change_breaks (ps : List Ty) (d : List Int)
    (ne : ps.map Ty.param ≠ f.params.map Ty.param) :
    bound f { f with params := ps, defaults := d } = .breaks :=
  other_symbol_breaks f _ (by simpa [Fn.sym] using ne)

theorem rename_breaks (n : String) (ne : n ≠ f.name) :
    bound f { f with name := n } = .breaks :=
  other_symbol_breaks f _ (by simp [Fn.sym, ne])

theorem const_change_breaks : bound f { f with constQual := !f.constQual } = .breaks :=
  other_symbol_breaks f _ (const_mangled f)

theorem ref_qualifier_change_breaks (r : RefQual) (ne : r ≠ f.refQual) :
    bound f { f with refQual := r } = .breaks :=
  other_symbol_breaks f _ (ref_qualifier_mangled f r ne)

theorem became_template_breaks (plain : f.isTemplate = false) (p : Placement) :
    bound f { f with isTemplate := true, placement := p } = .breaks :=
  other_symbol_breaks f _ (by simp [Fn.sym, plain])

/-- `inline` or `= delete` withdraws the library's definition. -/
theorem unplaced_breaks (p : Placement) (gone : p ≠ .library) :
    bound f { f with placement := p } = .breaks :=
  withdrawn_definition_breaks f _ gone

/-! ## What a client can use -/

/-- A returned class that became `const` no longer binds to `T &&`; a returned
scalar has no `const` to lose. -/
theorem const_object_does_not_bind (n : String) :
    convertible (.named n) (.rref (.named n)) = true ∧
      convertible (.const (.named n)) (.rref (.named n)) = false ∧
      convertible (.const .int) (.rref .int) = true := by
  refine ⟨?_, ?_, by decide⟩ <;>
    simp [convertible, conversion, standard, Ty.param, Ty.isClass, Ty.levels, qualifies]

/-- No use that compiles chooses a function that is not public, so neither
adding nor removing one changes what a client imports by its own calls. -/
theorem used_is_public (fs : List Fn) (u : Use) (g : Fn) (v : Int)
    (compiles : evaluate fs u = some v) (picks : chosen fs u = some g) :
    g.access = .pub ∧ g.placement ≠ .deleted := by
  unfold evaluate at compiles
  rw [picks] at compiles
  by_cases ok : usable g = true
  · simp [usable] at ok; exact ⟨ok.2, ok.1⟩
  · simp [ok] at compiles

/-- A hidden overload rejects every call that it wins: access is checked after
the choice, so the public overload is not tried again ([class.access]/6). -/
theorem hidden_choice_rejects (fs : List Fn) (u : Use) (g : Fn)
    (picks : chosen fs u = some g) (hidden : g.access ≠ .pub) : evaluate fs u = .none := by
  simp [evaluate, picks, usable, hidden]

/-- For every client that carries its own copies, whatever the library now
exports: an inline function or template that leaves the header keeps it. -/
theorem no_import_keeps (new : Library Sym Contract) : oldClient [] new = .keeps := rfl

/-- A call that spells template arguments is ill-formed once no function of
the header is a template, whatever ordinary functions it holds. -/
theorem explicit_call_needs_template (fs : List Fn) (u : Use)
    (none : ∀ g ∈ fs, g.isTemplate = false) : evaluate (templates fs) u = .none := by
  have : templates fs = [] := List.filter_eq_nil_iff.mpr fun g hg => by simp [none g hg]
  rw [this]; cases u <;> simp [evaluate, chosen, choose, unique]

/-- So a lost template is a source break for every client that spells one. -/
theorem lost_template_rejects (e : Edit) (u : Use) (used : u ∈ e.explicit)
    (none : ∀ g ∈ e.after, g.isTemplate = false) : e.row.rebuilt = .rejects := by
  apply ill_formed_rejects
  exact List.mem_append.mpr (.inr (List.mem_map.mpr
    ⟨u, used, explicit_call_needs_template e.after u none⟩))

/-- Two different functions with the same conversion ranks: neither is better
unless one of them alone is a template. Defaults do not enter. -/
theorem equal_ranks_tie (ranks : List Ics) (f g : Fn)
    (same : f.isTemplate = g.isTemplate) : better (ranks, f) (ranks, g) = false := by
  cases h : g.isTemplate <;> simp [better, wins_irrefl, same, h]

/-- A call is ill-formed when a new overload ties with the old one: the added
parameters all have defaults and the others convert alike. For every pair of
declarations and every call with arguments. -/
theorem tied_overload_rejects (f g : Fn) (args : List Arg) (o : Option Object)
    (ranks : List Ics) (c : Bool) (to : Ty) (ne : f ≠ g)
    (same : f.isTemplate = g.isTemplate) (scope : g.scope = f.scope) (name : g.name = f.name)
    (old : viable o args f = some ranks) (new : viable o args g = some ranks) :
    evaluate [f, g] (.call f.scope f.name args o c to) = .none := by
  have fg := equal_ranks_tie ranks f g same
  have gf := equal_ranks_tie ranks g f same.symm
  have ne' : g ≠ f := fun h => ne h.symm
  simp [evaluate, chosen, choose, unique, scope, name, old, new, fg, gf, ne, ne']

/-- With no viable candidate there is no best one, so the use is ill-formed. -/
theorem nothing_viable_rejects (fs : List Fn) (s : List String) (n : String)
    (args : List Arg) (o : Option Object) (c : Bool) (to : Ty)
    (none : ∀ g ∈ fs, g.scope = s → g.name = n → viable o args g = .none) :
    evaluate fs (.call s n args o c to) = .none := by
  have empty : (fs.filterMap fun f =>
      if f.scope = s && f.name = n then (viable o args f).map fun r => (r, f) else .none)
      = [] := by
    rw [List.filterMap_eq_nil_iff]
    intro g hg
    by_cases h : g.scope = s ∧ g.name = n
    · simp [h.1, h.2, none g hg h.1 h.2]
    · simp only [Bool.and_eq_true, decide_eq_true_eq, h, if_false]
  simp only [evaluate, chosen, choose]
  rw [empty]
  simp [unique]

/-- A removed or renamed member: the name finds nothing. -/
theorem lost_name_rejects (fs : List Fn) (s : List String) (n : String)
    (args : List Arg) (o : Option Object) (c : Bool) (to : Ty)
    (gone : ∀ g ∈ fs, g.name ≠ n) : evaluate fs (.call s n args o c to) = .none :=
  nothing_viable_rejects fs s n args o c to fun g hg _ h => absurd h (gone g hg)

/-- A removed default argument or an added parameter: a call that passes fewer
arguments than every declaration requires. -/
theorem missing_argument_rejects (fs : List Fn) (s : List String) (n : String)
    (args : List Arg) (o : Option Object) (c : Bool) (to : Ty)
    (short : ∀ g ∈ fs, args.length + g.defaults.length < g.params.length) :
    evaluate fs (.call s n args o c to) = .none :=
  nothing_viable_rejects fs s n args o c to fun g hg _ _ => by
    have := short g hg
    simp only [viable]
    exact if_neg (by omega)

/-- A `const` object needs a `const` or a static member. -/
theorem const_object_rejects (fs : List Fn) (s : List String) (n : String)
    (args : List Arg) (o : Object) (c : Bool) (to : Ty) (is : o.isConst = true)
    (plain : ∀ g ∈ fs, g.member = true ∧ g.constQual = false) :
    evaluate fs (.call s n args (some o) c to) = .none :=
  nothing_viable_rejects fs s n args (some o) c to fun g hg _ _ => by
    simp [viable, objectConversion, is, (plain g hg).1, (plain g hg).2]

/-- A constant expression calls only `constexpr` functions ([expr.const]). -/
theorem constant_needs_constexpr (fs : List Fn) (s : List String) (n : String)
    (args : List Arg) (o : Option Object) (to : Ty)
    (none : ∀ g ∈ fs, g.isConstexpr = false) (picked : Fn) (from_fs : picked ∈ fs)
    (picks : choose fs s n args o = some picked) :
    evaluate fs (.call s n args o true to) = .none := by
  simp [evaluate, chosen, picks, none picked from_fs]

/-- A client that reads `noexcept` of the call sees it added or removed. -/
theorem noexcept_read_differs (fs gs : List Fn) (s : List String) (n : String)
    (args : List Arg) (o : Option Object) (f g : Fn)
    (before : choose fs s n args o = some f) (after : choose gs s n args o = some g)
    (uf : usable f = true) (ug : usable g = true) (ne : f.isNoexcept ≠ g.isNoexcept) :
    evaluate fs (.noexceptOf s n args o) ≠ evaluate gs (.noexceptOf s n args o) := by
  simp only [evaluate, chosen, before, after, uf, ug]
  cases hf : f.isNoexcept <;> cases hg : g.isNoexcept <;> simp_all

end AbiLean.ApiBasis.Methods
