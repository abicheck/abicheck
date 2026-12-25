import AbiLean.ApiBasis.Class

/-!
# What holds for every class

The rules behind the rows of `Special`, for all declarations. The rows only
instantiate them.
-/
namespace AbiLean.ApiBasis

/-! ## Who defines a member -/

/-- The client emits what the compiler adds: a class that gives a member up to
it takes the library's definition away. -/
theorem added_is_implicit (c : Class) (m : Member) (h : m ∈ c.added) :
    m.origin = .implicit ∧ m.fn.placement ≠ .library := by
  unfold Class.added at h
  simp only [List.mem_append] at h
  rcases h with (((h | h) | h) | h) | h <;> split at h <;>
    simp only [List.mem_cons, List.not_mem_nil, or_false, false_or] at h
  all_goals first
    | (subst h; constructor
       · rfl
       · simp only [Class.implicit]; split <;> decide)
    | (rcases h with h | h <;> subst h <;> constructor <;>
        first | rfl | (simp [Class.implicit]))

theorem added_not_user_provided (c : Class) (m : Member) (h : m ∈ c.added) :
    m.userProvided = false := by simp [Member.userProvided, (added_is_implicit c m h).1]

/-- A constructor exports `C1` and `C2`, a destructor `D1` and `D2`. -/
theorem two_entries (m : Member) (h : m.role = .ctor ∨ m.role = .dtor) :
    m.entries = [.complete, .base] := by
  rcases h with h | h <;> simp [Member.entries, h]

/-- So a client's variable and a client's derived class import different symbols. -/
theorem entries_differ (h : Header) (f : Fn) :
    (fnImport h .complete f).1 ≠ (fnImport h .base f).1 := by simp [fnImport]

/-- What a class provides itself takes part in every choice. -/
theorem provided_mem_all (c : Class) (m : Member) (mem : m ∈ c.members)
    (user : m.userProvided = true) : m ∈ c.all := by
  have : m.origin = .user := by simp [Member.userProvided] at user; exact user.1
  exact List.mem_filter.mpr ⟨List.mem_append.mpr (.inl mem), by simp [Class.lacks, this]⟩

/-! ## Passing by value (Itanium 3.1.1) -/

/-- For every class: a user-provided copy constructor, move constructor or
destructor sends its values by address. -/
theorem user_provided_passes_by_address (h : Header) (c : Class) (m : Member) (n : Nat)
    (mem : m ∈ c.members) (user : m.userProvided = true)
    (which : m.role = .dtor ∨
      (m.role = .ctor ∧ (m.fn.params = c.copied ∨ m.fn.params = c.moved))) :
    nontrivial h (n + 1) c = true := by
  have provided := user
  simp only [Member.userProvided, Bool.and_eq_true, decide_eq_true_eq] at provided
  have : c.callMembers.any (h.nontrivialMember (n + 1) c) = true := by
    refine List.any_eq_true.mpr ⟨m, List.mem_filter.mpr
      ⟨provided_mem_all c m mem user, ?_⟩,
      by simp [Header.nontrivialMember, Header.deletes, user, provided]⟩
    rcases which with w | ⟨w, p⟩
    · simp [w]
    · rcases p with p | p <;> simp [w, p]
  simp [nontrivial, this]

/-- A copyable class without parts that provides none of the three is passed
in registers, whatever else it declares. -/
theorem nothing_provided_passes_in_registers (h : Header) (c : Class) (n : Nat)
    (none : ∀ m ∈ c.members, m.userProvided = false ∨ m.role = .assign ∨
      m.role = .method ∨ m.role = .convert)
    (whole : c.parts = []) (copy : c.declares .ctor c.copied = false)
    (move : c.moveDeclared = false) : nontrivial h (n + 1) c = false := by
  have user : c.callMembers.any (h.nontrivialMember (n + 1) c) = false := by
    refine List.any_eq_false.mpr fun m hm => ?_
    have : m.userProvided = false := by
      obtain ⟨hm, sel⟩ := List.mem_filter.mp hm
      rcases List.mem_append.mp (List.mem_filter.mp hm).1 with hm | hm
      · rcases none m hm with u | r | r | r
        · exact u
        all_goals simp [r] at sel
      · exact added_not_user_provided c m hm
    simp [Header.nontrivialMember, this, Header.partsOf, whole]
  have usable : (c.callMembers.filter (·.role = .ctor)).all (h.deletes (n + 1) c) = false := by
    refine List.all_eq_false.mpr ⟨c.implicit .ctor c.name c.copied c.moveDeclared, ?_, ?_⟩
    · refine List.mem_filter.mpr ⟨List.mem_filter.mpr
        ⟨List.mem_filter.mpr ⟨List.mem_append.mpr (.inr ?_), ?_⟩, ?_⟩, ?_⟩
      · simp [Class.added, copy]
      · simp [Class.lacks, Class.implicit, Class.copied, Class.moved]
      · simp [Class.implicit]
      · simp [Class.implicit]
    · simp [Header.deletes, Class.implicit, move, Header.partsOf, whole]
  simp only [nontrivial, user, usable, Bool.or_self]

/-- Assignment has no part in the rule: a class that gains a copy assignment
operator, user-provided or not, is passed as before. -/
theorem copy_assignment_keeps_passing (h : Header) (c : Class) (a : Member) (n : Nat)
    (role : a.role = .assign) (params : a.fn.params = c.copied)
    (none : ∀ m ∈ c.members, m.userProvided = false ∨ m.role = .assign ∨
      m.role = .method ∨ m.role = .convert)
    (whole : c.parts = []) (copy : c.declares .ctor c.copied = false)
    (move : c.moveDeclared = false) :
    nontrivial h (n + 1) { c with members := a :: c.members } = nontrivial h (n + 1) c := by
  rw [nothing_provided_passes_in_registers h c n none whole copy move]
  refine nothing_provided_passes_in_registers h _ n ?_ whole ?_ ?_
  · intro m hm
    rcases List.mem_cons.mp hm with e | hm
    · exact .inr (.inl (e ▸ role))
    · exact none m hm
  · simpa [Class.declares, Class.copied, role] using copy
  · simp only [Class.moveDeclared, Class.declares, Class.moved, List.any_cons, role, params,
      Class.copied, Bool.or_eq_false_iff] at move ⊢
    simpa using move

/-- For every library function: a change of how it is called breaks each
client that calls it, though the symbol still binds. -/
theorem call_contract_change_breaks (old new : Header) (e : Entry) (f : Fn)
    (lib : Library (Sym × Entry) CallContract)
    (binds : bind lib (f.sym, e) = some (f.callContract new))
    (ne : f.callContract new ≠ f.callContract old) :
    oldClient [fnImport old e f] lib = .breaks :=
  changed_contract_breaks _ _ (fnImport old e f) _ (List.mem_singleton.mpr rfl) binds ne

/-- One by-value parameter whose class changes sides is such a change. -/
theorem by_value_parameter_changes_contract (old new : Header) (f : Fn) (t : Ty)
    (mem : t ∈ f.params) (ne : pass new t ≠ pass old t) :
    f.callContract new ≠ f.callContract old := by
  intro eq
  have : f.params.map (pass new) = f.params.map (pass old) := congrArg CallContract.params eq
  exact ne (List.map_inj_left.mp this t mem)

/-- A reference parameter never is: the class behind it may change freely. -/
theorem reference_passing_fixed (old new : Header) (t : Ty) :
    pass new (.ref t) = pass old (.ref t) := rfl

/-- Itanium 2.7: a user-provided destructor puts a count before every array. -/
theorem destructor_needs_cookie (h : Header) (c : Class) (m : Member) (mem : m ∈ c.members)
    (role : m.role = .dtor) (user : m.userProvided = true) : cookie h c = true := by
  have : (c.of .dtor).any (·.userProvided) = true :=
    List.any_eq_true.mpr ⟨m, List.mem_filter.mpr
      ⟨provided_mem_all c m mem user, by simp [role]⟩, user⟩
  simp [cookie, Header.depth, cookie.runsDtor, this]

/-! ## `explicit`, access and conversion targets -/

theorem explicit_not_mangled (h : Header) (e : Entry) (f : Fn) (b : Bool) :
    fnImport h e { f with isExplicit := b } = fnImport h e f := rfl

/-- `cv <type>`: retyping a conversion function renames it. -/
theorem conversion_target_mangled (h : Header) (f g : Fn) (t u : Ty) (ne : t ≠ u) :
    (fnImport h (.cv t) f).1 ≠ (fnImport h (.cv u) g).1 := by simp [fnImport, ne]

theorem best_mem {α : Type} [DecidableEq α] (cs : List (List Ics × α)) (a : α)
    (h : best cs = some a) : ∃ r, (r, a) ∈ cs := by
  unfold best unique at h
  split at h
  · rename_i c eq
    have : c ∈ cs := (List.mem_filter.mp (eq ▸ List.mem_singleton.mpr rfl)).1
    exact ⟨c.1, by cases h; exact this⟩
  · cases h

/-- For every class: `T x = v` never calls an explicit constructor. -/
theorem copy_init_skips_explicit (c : Class) (args : List Arg) (m : Member)
    (h : chooseCtor c .copy args = some m) : m.fn.isExplicit = false := by
  obtain ⟨r, mem⟩ := best_mem _ _ h
  obtain ⟨m', hm, eq⟩ := List.mem_filterMap.mp mem
  cases v : viable (some {}) args m'.fn <;> simp only [v, Option.map_none', Option.map_some',
    Option.some.injEq, Prod.mk.injEq, reduceCtorEq] at eq
  have := (List.mem_filter.mp hm).2
  rw [← eq.2]; simpa using this

/-- Nor does `T x = {…}`, which rejects the program instead. -/
theorem copy_list_init_rejects_explicit (c : Class) (args : List Arg) (m : Member)
    (h : chooseCtor c .copyList args = some m) : m.fn.isExplicit = false := by
  have := (Option.filter_eq_some.mp h).2
  simpa using this

/-- And an implicit conversion never calls an explicit conversion function. -/
theorem implicit_conversion_skips_explicit (c : Class) (to : Ty) (m : Member)
    (h : chooseConversion c to false = some m) : m.fn.isExplicit = false := by
  obtain ⟨r, mem⟩ := best_mem _ _ h
  obtain ⟨m', hm, eq⟩ := List.mem_filterMap.mp mem
  obtain ⟨_, _, e⟩ := Option.map_eq_some'.mp eq
  have := (List.mem_filter.mp hm).2
  cases e; simpa using this

/-- Withdrawing the last way to call a member rejects every use of it. -/
theorem unusable_rejects (h : Header) (e : Entry) (n : Nat) (f : Fn)
    (bad : f.access ≠ .pub ∨ f.placement = .deleted) : callFn h e n f = none := by
  rcases bad with b | b <;> simp [callFn, usable, b]

/-! ## Aggregates ([dcl.init.aggr]) -/

/-- For every class: one constructor of its own ends aggregate initialization. -/
theorem constructor_ends_aggregate (c : Class) (m : Member) (cxx20 : Bool)
    (mem : m ∈ c.members) (role : m.role = .ctor) (user : m.userProvided = true) :
    c.aggregate cxx20 = false := by
  have : (c.members.any fun m =>
      m.role = .ctor && (cxx20 || m.userProvided || m.fn.isExplicit)) = true :=
    List.any_eq_true.mpr ⟨m, mem, by simp [role, user]⟩
  simp only [Class.aggregate, this, Bool.not_true, Bool.false_and]

/-- C++20 counts a defaulted or deleted one as well. -/
theorem declared_constructor_ends_aggregate_since_cxx20 (c : Class) (m : Member)
    (mem : m ∈ c.members) (role : m.role = .ctor) : c.aggregate true = false := by
  have : (c.members.any fun m =>
      m.role = .ctor && (true || m.userProvided || m.fn.isExplicit)) = true :=
    List.any_eq_true.mpr ⟨m, mem, by simp [role]⟩
  simp only [Class.aggregate, this, Bool.not_true, Bool.false_and]

/-! ## Member and free operators -/

/-- A member's name holds its class: moving an operator in or out renames it. -/
theorem member_and_free_differ (m f : Fn) (e : Entry) (h : Header)
    (inside : m.scope ≠ []) (outside : f.scope = []) :
    (fnImport h e m).1 ≠ (fnImport h e f).1 := by
  intro eq
  have : m.sym.scope = f.sym.scope := by
    have := congrArg (·.1) eq
    simp only [fnImport] at this
    rw [this]
  exact inside (by simpa [Fn.sym, outside] using this)

end AbiLean.ApiBasis
