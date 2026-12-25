import AbiLean.ApiBasis.Layout.Class

/-!
# Slots, base subobjects and derived classes, for every program
-/
namespace AbiLean.ApiBasis.Class
open AbiLean.Layout (FType alignUp)

/-! ## Slots, for every table -/

theorem slotIndex_spec {ss : List Slot} {id : Id} {k : Nat} (h : slotIndex ss id = some k) :
    (ss[k]?).map (·.id) = some id := by
  induction ss generalizing k with
  | nil => cases h
  | cons s ss ih =>
    unfold slotIndex at h
    split at h
    · next e => cases h; simp [e]
    · cases g : slotIndex ss id with
      | none => simp [g] at h
      | some j =>
        simp only [g, Option.map_some', Option.some.injEq] at h
        rw [← h]
        simpa using ih g

/-- Appending leaves the index of every slot. -/
theorem slotIndex_append (a b : List Slot) {id : Id} {k : Nat} (h : slotIndex a id = some k) :
    slotIndex (a ++ b) id = some k := by
  induction a generalizing k with
  | nil => cases h
  | cons s ss ih =>
    simp only [List.cons_append, slotIndex] at h ⊢
    split at h
    · next e => simp [e, h]
    · next e =>
      cases g : slotIndex ss id with
      | none => simp [g] at h
      | some j => simp only [g] at h; simp only [e, if_false, List.append_eq, ih g]; exact h

/-- Slots behind a list that does not hold the function are its length later. -/
theorem slotIndex_behind (a b : List Slot) {id : Id} (absent : slotIndex a id = none) :
    slotIndex (a ++ b) id = (slotIndex b id).map (· + a.length) := by
  induction a with
  | nil => simp
  | cons s ss ih =>
    simp only [slotIndex] at absent
    split at absent
    · cases absent
    · next e =>
      have none : slotIndex ss id = none := by
        cases g : slotIndex ss id <;> simp_all
      simp only [List.cons_append, slotIndex, e, if_false, List.append_eq, ih none,
        Option.map_map, List.length_cons]
      congr 1

/-- **An inserted slot moves every later one by one**, and the index the old
client compiled in now names another function. -/
theorem insert_moves_later (a b : List Slot) (x : Slot) {id : Id} {k : Nat}
    (new : x.id ≠ id) (before : slotIndex a id = none) (h : slotIndex (a ++ b) id = some k) :
    slotIndex (a ++ x :: b) id = some (k + 1) ∧
      ((a ++ x :: b)[k]?).map (·.id) ≠ some id := by
  rw [slotIndex_behind a b before] at h
  cases g : slotIndex b id with
  | none => simp [g] at h
  | some j =>
    simp only [g, Option.map_some', Option.some.injEq] at h
    refine ⟨by rw [slotIndex_behind a _ before]; simp [slotIndex, new, g, ← h]; omega, ?_⟩
    rw [← h, List.getElem?_append_right (by omega), Nat.add_sub_cancel]
    cases j with
    | zero => simpa using new
    | succ j =>
      -- A slot before the first match does not match.
      have first : ∀ (l : List Slot) (j : Nat), slotIndex l id = some (j + 1) →
          (l[j]?).map (·.id) ≠ some id := by
        intro l
        induction l with
        | nil => intro j h; cases h
        | cons s ss ih =>
          intro j h
          simp only [slotIndex] at h
          split at h
          · cases h
          · next e =>
            cases q : slotIndex ss id with
            | none => simp [q] at h
            | some i =>
              simp only [q, Option.map_some', Option.some.injEq] at h
              have hi : i = j := by omega
              subst hi
              cases i with
              | zero => simpa using e
              | succ i => simpa using ih i q
      simpa using first b j g

/-! ## Calls and derived classes, for every program -/

theorem find_name {t : Table} {c : String} {i : Info} (h : t.find c = some i) :
    i.decl.name = c := by simpa using List.find?_some h

/-- **A client that calls a virtual function through slot *k* keeps running
iff slot *k* of the new table still is that function.** -/
theorem virtual_call_keeps_iff (o n : Program) (c : String) (id f : Id) (k : Nat)
    (hold : holds o (.callVia c id) = [(.slot c k, .runs f)]) :
    iface.old o n [.callVia c id] = .keeps ↔
      (((tables n).find c).bind fun j => (j.slots[k]?).map (·.id)) = some f := by
  rw [Interface.old_keeps_iff]
  constructor
  · intro h
    have mem : (Key.slot c k, Answer.runs f) ∈ holds o (.callVia c id) := by
      rw [hold]; exact List.mem_singleton.mpr rfl
    have := h (.callVia c id) (List.mem_singleton.mpr rfl) _ mem
    simp only [iface, provides] at this
    cases q : (tables n).find c with
    | none => simp [q] at this
    | some j =>
      cases g : j.slots[k]? with
      | none => simp [q, g] at this
      | some s => simpa [q, g] using this
  · intro h u hu key hk
    cases List.mem_singleton.mp hu
    have hk : key ∈ holds o (.callVia c id) := hk
    rw [hold] at hk
    cases List.mem_singleton.mp hk
    simp only [iface, provides]
    cases q : (tables n).find c with
    | none => simp [q] at h
    | some j =>
      cases g : j.slots[k]? with
      | none => simp [q, g] at h
      | some s => simpa [q, g] using h

/-- **A virtual function appended after the last slot keeps every call.** -/
theorem appended_virtual_keeps_calls (o n : Program) (c : String) (id f : Id) (i j : Info)
    (more : List Slot) (k : Nat) (hold : holds o (.callVia c id) = [(.slot c k, .runs f)])
    (is : (tables n).find c = some j) (grew : j.slots = i.slots ++ more)
    (slot : slotIndex i.slots f = some k) :
    iface.old o n [.callVia c id] = .keeps := by
  rw [virtual_call_keeps_iff o n c id f k hold, is]
  simp only [Option.some_bind, grew]
  exact slotIndex_spec (slotIndex_append _ more slot)

theorem override_append (c : String) (ms : List Method) (m : Method) (s : Slot)
    (fresh : m.matches s.id = false) : override c (ms ++ [m]) s = override c ms s := by
  simp only [override, List.find?_append]
  cases ms.find? (fun m => m.matches s.id) with
  | some x => rfl
  | none => simp only [List.find?, fresh, Option.none_or]

/-- A class that declares its destructor, or has no virtual one to override,
has no undeclared destructor that takes slots. -/
theorem no_implicit_dtor (t : Table) (d : Decl)
    (own : (d.declares dtorName).isSome = true ∨ ∀ b ∈ d.bases, ∀ i, t.find b.name = some i →
      ∀ s ∈ i.allSlots, s.id.name ≠ dtorName) :
    d.implicitDtor ((d.bases.filterMap fun b => (t.find b.name).map (b, ·)).flatMap
      (·.2.allSlots)) = [] := by
  unfold Decl.implicitDtor
  rcases own with own | own
  · cases h : d.declares dtorName with
    | none => simp [h] at own
    | some m => simp
  · rw [if_neg]
    simp only [Bool.and_eq_true, not_and]
    intro _ h
    obtain ⟨s, hs, e⟩ := List.any_eq_true.mp h
    obtain ⟨x, hx, hs⟩ := List.mem_flatMap.mp hs
    obtain ⟨b, hb, q⟩ := List.mem_filterMap.mp hx
    cases g : t.find b.name with
    | none => simp [g] at q
    | some i =>
      simp only [g, Option.map_some', Option.some.injEq] at q
      subst q
      exact own b hb i g s hs (by simpa using e)

/-- **A virtual function declared last that overrides nothing takes a slot
after every other one**: no old slot of the class changes. The class declares
its destructor or no base has a virtual one: an implicit one comes last. -/
theorem appended_method_appends_slots (t : Table) (d : Decl) (m : Method)
    (dynamic : d.methods.any (·.isVirtual) = true)
    (own : (d.declares dtorName).isSome = true ∨ ∀ b ∈ d.bases, ∀ i, t.find b.name = some i →
      ∀ s ∈ i.allSlots, s.id.name ≠ dtorName)
    (fresh : ∀ b ∈ d.bases, ∀ i, t.find b.name = some i →
      ∀ s ∈ i.slots, m.matches s.id = false) :
    ∃ more, (describe t { d with methods := d.methods ++ [m] }).slots =
      (describe t d).slots ++ more := by
  have before := no_implicit_dtor t d own
  have after := no_implicit_dtor t { d with methods := d.methods ++ [m] } (own.imp_left (by
    intro h
    simp only [Decl.declares, List.find?_append] at h ⊢
    cases q : d.methods.find? (fun m => m.id.name = dtorName) with
    | none => simp [q] at h
    | some x => rfl))
  apply Exists.intro
  · simp only [describe, before, after, List.append_nil, List.any_append, dynamic, Bool.true_or, newSlots, List.flatMap_append,
      ← List.append_assoc]
    refine congrArg (· ++ _) (congrArg (· ++ _) (List.map_congr_left ?_))
    intro s hs
    apply override_append
    cases p : List.find? (fun x => x.dynamic) (((d.bases.filterMap fun b =>
        (t.find b.name).map (b, ·)).filter fun x => !x.1.isVirtual).map (·.2)) with
    | none => simp [p] at hs
    | some i =>
      simp only [p, Option.map_some', Option.getD_some] at hs
      have mem := List.mem_of_find?_eq_some p
      obtain ⟨x, hx, rfl⟩ := List.mem_map.mp mem
      obtain ⟨b, hb, e⟩ := List.mem_filterMap.mp (List.mem_filter.mp hx).1
      cases g : t.find b.name with
      | none => simp [g] at e
      | some j =>
        simp only [g, Option.map_some', Option.some.injEq] at e
        subst e
        exact fresh b hb j g s hs

/-- **One inserted before the called slot breaks the call.** -/
theorem inserted_virtual_breaks_calls (o n : Program) (c : String) (id f : Id) (i j : Info)
    (a b : List Slot) (x : Slot) (k : Nat)
    (hold : holds o (.callVia c id) = [(.slot c k, .runs f)])
    (is : (tables n).find c = some j) (old : i.slots = a ++ b) (new : j.slots = a ++ x :: b)
    (other : x.id ≠ f) (before : slotIndex a f = none)
    (slot : slotIndex i.slots f = some k) :
    iface.old o n [.callVia c id] = .breaks := by
  cases h : iface.old o n [.callVia c id] with
  | breaks => rfl
  | keeps =>
    rw [virtual_call_keeps_iff o n c id f k hold, is] at h
    simp only [Option.some_bind, new] at h
    exact absurd h (insert_moves_later a b x other before (old ▸ slot)).2

/-- **A class the client derives from breaks with any change of its tables**,
the ones of its other bases included: the library calls by the new tables, the
client's object carries the old ones. -/
theorem derived_class_breaks (o n : Program) (c : String) (overrides : List Id) (i j : Info)
    (uses : List Use) (used : .derive c overrides ∈ uses)
    (was : (tables o).find c = some i) (is : (tables n).find c = some j)
    (ne : j.shape ≠ i.shape) : iface.old o n uses = .breaks :=
  iface.old_breaks_of o n uses _ (.table c, i.shape) used
    (by simp [iface, holds, was]) (by simp [iface, provides, is, ne])

/-- A change of the primary table is one, -/
theorem primary_slots_in_shape {i j : Info}
    (ne : j.slots.map (·.id) ≠ i.slots.map (·.id)) : j.shape ≠ i.shape := by
  intro h
  injection h with h _ _ _
  exact ne h

/-- and so is a virtual function a second base gained: its table is longer. -/
theorem secondary_slots_in_shape {i j : Info}
    (ne : j.secondary.map (·.slots.length) ≠ i.secondary.map (·.slots.length)) :
    j.shape ≠ i.shape := by
  intro h
  injection h with _ h _ _
  have := congrArg (List.map fun x : String × Nat × List Id => x.2.2.length) h
  simp only [List.map_map] at this
  apply ne
  simpa [Function.comp_def, SubTable.shape] using this

/-- So even an appended virtual function breaks a client that derives. -/
theorem appended_virtual_breaks_derived (o n : Program) (c : String) (overrides : List Id)
    (i j : Info) (s : Slot) (more : List Slot) (uses : List Use)
    (used : .derive c overrides ∈ uses) (was : (tables o).find c = some i)
    (is : (tables n).find c = some j) (grew : j.slots = i.slots ++ s :: more) :
    iface.old o n uses = .breaks :=
  derived_class_breaks o n c overrides i j uses used was is (primary_slots_in_shape (by
    rw [grew, List.map_append]
    intro h
    have := congrArg List.length h
    simp at this))

/-- A pure function the client's class does not override leaves it abstract. -/
theorem pure_virtual_rejects_derived (o n : Program) (c : String) (overrides : List Id)
    (j : Info) (s : Slot) (uses : List Use) (used : .derive c overrides ∈ uses)
    (is : (tables n).find c = some j) (mem : s ∈ j.slots) (pure : s.pure = true)
    (missing : overrides.contains s.id.function = false) :
    iface.new o n uses = .rejects :=
  iface.ill_formed_use_rejects o n uses _ used (by
    have : j.abstract overrides = true :=
      List.any_eq_true.mpr ⟨s, List.mem_append_left _ mem, by simp only [pure, missing]; rfl⟩
    simp only [iface, run, compiles, is, Option.some_bind, this]
    simp)

/-- The same tables, layouts and exports keep every client of a program. -/
theorem same_tables_keep (o n : Program) (uses : List Use)
    (same : ∀ k, provides n k = provides o k)
    (sound : iface.Sound o uses) : iface.old o n uses = .keeps :=
  iface.same_library_keeps o n same uses sound

/-! ## Base subobjects -/

theorem alignUp_strict (s s' a : Nat) (ha : 0 < a) (grew : s + a ≤ s') :
    alignUp s a < alignUp s' a := by
  have := AbiLean.Layout.alignUp_lt s a ha
  have := AbiLean.Layout.le_alignUp s' a ha
  omega

/-- A class without virtual functions puts its first member behind its base. -/
theorem member_after_base (t : Table) (c : String) (b : Info) (f : FType) (fs : List FType)
    (found : t.find b.decl.name = some b) (solid : b.empty = false) (static : b.dynamic = false)
    (novirtual : b.vbases = []) :
    (describe t { name := c, bases := [⟨b.decl.name, false, .pub⟩], fields := f :: fs }).fields.drop
        b.fields.length =
      (f.name, alignUp b.nvsize f.align) ::
        (fs.map (·.name)).zip (AbiLean.Layout.offsetsFrom (alignUp b.nvsize f.align + f.size) fs) := by
  have zero : alignUp 0 b.nvalign = 0 := by
    unfold alignUp
    rcases Nat.eq_zero_or_pos b.nvalign with h | h
    · simp [h]
    · rw [Nat.div_eq_of_lt (by omega)]; simp
  simp [describe, found, solid, static, novirtual, Table.head, Info.part, List.eraseDups,
    List.eraseDups.loop, AbiLean.Layout.offsetsFrom, zero, shift, List.filter]

/-- **A base that grows by at least the member's alignment moves the first
member of every such derived class.** -/
theorem base_growth_moves_member (t t' : Table) (c : String) (b b' : Info) (f : FType)
    (fs : List FType) (found : t.find b.decl.name = some b)
    (found' : t'.find b'.decl.name = some b')
    (solid : b.empty = false) (solid' : b'.empty = false)
    (static : b.dynamic = false) (static' : b'.dynamic = false)
    (novirtual : b.vbases = []) (novirtual' : b'.vbases = [])
    (ha : 0 < f.align) (grew : b.nvsize + f.align ≤ b'.nvsize) :
    ∃ at₀ at₁ rest rest',
      (describe t { name := c, bases := [⟨b.decl.name, false, .pub⟩], fields := f :: fs }).fields.drop
        b.fields.length = (f.name, at₀) :: rest ∧
      (describe t' { name := c, bases := [⟨b'.decl.name, false, .pub⟩], fields := f :: fs }).fields.drop
        b'.fields.length = (f.name, at₁) :: rest' ∧ at₀ < at₁ :=
  ⟨_, _, _, _, member_after_base t c b f fs found solid static novirtual,
    member_after_base t' c b' f fs found' solid' static' novirtual',
    alignUp_strict _ _ _ ha grew⟩

/-- A member that moves breaks every client that reads it. -/
theorem moved_member_breaks (o n : Program) (uses : List Use) (c f : String) (x : Answer)
    (used : .field c f ∈ uses) (held : (.member c f, x) ∈ holds o (.field c f))
    (moved : provides n (.member c f) ≠ some x) : iface.old o n uses = .breaks :=
  iface.old_breaks_of o n uses _ _ used held moved

end AbiLean.ApiBasis.Class
