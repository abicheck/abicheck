import AbiLean.ApiBasis.Class
import AbiLean.ApiBasis.Layout.Interface
import AbiLean.Layout
import AbiLean.FuncFragment

/-!
# Records: member layout with bit-fields, and what a client does with one

Layout follows the System V x86-64 psABI (3.1.2): a member goes to the next
multiple of its alignment, a bit-field stays in the storage unit of its type
if it fits there, `: 0` closes the unit, `packed` drops the alignment. For
records without bit-fields this is `AbiLean.Layout` (`place_plain`), whose
theorems then hold here.
-/
namespace AbiLean.ApiBasis.Record
open AbiLean.Layout (FType alignUp)
open AbiLean.FuncFragment (Cls)

/-- How a member is declared, by what its bits are. -/
inductive Rep where
  | signed | unsigned | float
  /-- A pointer to a named type, possibly to const. -/
  | pointer (to : String) (const : Bool := false)
  /-- A pointer to a function of this signature. -/
  | code (signature : String)
  | record (name : String)
  deriving DecidableEq, Repr

/-- What two binaries must agree on: the target of a pointer is a type of its
own, and no bit of the pointer. -/
def Rep.erased : Rep → Rep
  | .pointer _ _ => .pointer ""
  | r => r

structure Member where
  name : String
  rep : Rep
  size : Nat
  align : Nat := size
  /-- Array bound. -/
  count : Nat := 1
  /-- Bit-field width; `some 0` is the unnamed barrier. -/
  bits : Option Nat := none
  isConst : Bool := false
  isVolatile : Bool := false
  access : Access := .pub
  /-- What the library keeps there: a rename does not change it. -/
  means : String := name
  deriving DecidableEq, Repr

def Member.ftype (m : Member) : FType := ⟨m.name, m.size * m.count, m.align⟩

/-- Width in bits. -/
def Member.width (m : Member) : Nat := m.bits.getD (8 * (m.size * m.count))

/-- The bit a member starts at when the previous one ended at `pos`. -/
def Member.start (packed : Bool) (pos : Nat) (m : Member) : Nat :=
  match m.bits with
  | none => alignUp pos (8 * if packed then 1 else m.align)
  | some 0 => alignUp pos (8 * m.align)
  | some w =>
    if packed || pos / (8 * m.size) = (pos + w - 1) / (8 * m.size) then pos
    else alignUp pos (8 * m.align)

def placeFrom (packed : Bool) : Nat → List Member → List (Member × Nat)
  | _, [] => []
  | pos, m :: ms =>
    let s := m.start packed pos
    (m, s) :: placeFrom packed (s + m.width) ms

def endFrom (packed : Bool) : Nat → List Member → Nat
  | pos, [] => pos
  | pos, m :: ms => endFrom packed (m.start packed pos + m.width) ms

/-- `struct` and `class` declare one kind of type; `union` another. -/
inductive Key where
  | struct | union
  deriving DecidableEq, Repr

structure Decl where
  members : List Member
  key : Key := .struct
  packed : Bool := false
  /-- `alignas` on the record, 1 when absent. -/
  alignas : Nat := 1
  /-- The definition is in the public header; the library always has one. -/
  visible : Bool := true
  /-- The name its special members spell the type with. -/
  tag : String := ""
  /-- The constructors, destructor and assignments a C++ header declares. -/
  special : List ApiBasis.Member := []
  /-- The library functions that take the record. -/
  functions : List String := []
  /-- The record is part of the interface. -/
  declared : Bool := true
  deriving DecidableEq, Repr

/-- An unnamed bit-field does not raise the alignment of the record. -/
def Decl.align (d : Decl) : Nat :=
  let own := (d.members.filter fun m => m.bits ≠ some 0).foldl
    (fun a m => max a (if d.packed then 1 else m.align)) 1
  max d.alignas own

def Decl.places (d : Decl) : List (Member × Nat) :=
  match d.key with
  | .struct => placeFrom d.packed 0 d.members
  | .union => d.members.map (·, 0)

def Decl.size (d : Decl) : Nat :=
  let bits := match d.key with
    | .struct => endFrom d.packed 0 d.members
    | .union => d.members.foldl (fun a m => max a m.width) 0
  alignUp (alignUp bits 8 / 8) d.align

/-! ## Passing by value -/

inductive Passing where
  /-- Not trivial for calls: a pointer to the caller's temporary. -/
  | reference
  /-- Over 16 bytes: on the stack, or through a hidden result pointer. -/
  | memory
  | registers (eightbytes : List Cls)
  deriving DecidableEq, Repr

def Rep.cls : Rep → Cls
  | .float => .sse
  | _ => .integer

/-- Trivial for the purposes of calls: what the declared and the implicit
special members say (Itanium C++ ABI 3.1.1). No member here is of class type. -/
def Decl.trivial (d : Decl) : Bool :=
  !nontrivial { classes := [] } 1 { name := d.tag, members := d.special }

def Decl.passing (d : Decl) : Passing :=
  if !d.trivial then .reference
  else if d.size > 16 then .memory
  else .registers <| (List.range ((d.size + 7) / 8)).map fun k =>
    if d.places.any fun (m, s) =>
        m.rep.cls = .integer && decide (s < 64 * (k + 1)) && decide (64 * k < s + m.width)
    then .integer else .sse

/-! ## The interface -/

inductive Use where
  /-- The client allocates the record, alone and in arrays. -/
  | store
  /-- It allocates one and prints every byte, padding included. -/
  | dump
  | read (field : String) (means : String := field)
  | write (field : String) (means : String := field)
  /-- `T *p = r.field;` for a pointer member to non-const `T`. -/
  | readMutable (field : String) (to : String) (means : String := field)
  /-- It passes or returns the record by value. -/
  | byValue
  /-- It names the type with its key, as C must: `struct S *p`. -/
  | name (key : Key)
  /-- It calls a library function on a pointer to the record. -/
  | call (function : String)
  deriving DecidableEq, Repr

inductive Answer where
  | extent (size align : Nat)
  | place (bit width : Nat) (rep : Rep)
  | passing (p : Passing)
  | exported
  deriving DecidableEq, Repr

def Decl.find (d : Decl) (f : String) : Option (Member × Nat) :=
  d.places.find? fun p => p.1.means = f

def Decl.answer (d : Decl) : Use → Option Answer
  | .store | .dump => some (.extent d.size d.align)
  | .read _ f | .write _ f | .readMutable _ _ f =>
    (d.find f).map fun (m, s) => .place s m.width m.rep.erased
  | .byValue => some (.passing d.passing)
  | .name _ => none
  | .call f => if d.functions.contains f then some .exported else none

/-- The client sees a member: the definition is in the header and grants it. -/
def Decl.names (d : Decl) (f : String) : Option Member :=
  if d.declared && d.visible then
    (d.members.find? fun m => m.name = f).filter fun m => m.access = .pub
  else none

/-- What a use prints. The library writes one value per member name. -/
def Decl.run (d : Decl) : Use → Option Nat
  | .store | .byValue => if d.declared && d.visible then some 0 else none
  | .dump => if d.declared && d.visible then some d.size else none
  | .read f _ => (d.names f).map fun _ => 0
  | .write f _ => ((d.names f).filter fun m => !m.isConst).map fun _ => 0
  | .readMutable f t _ => ((d.names f).filter fun m => m.rep = .pointer t).map fun _ => 0
  | .name k => if d.declared && d.key = k then some 0 else none
  | .call f => if d.functions.contains f then some 0 else none

def compiledIn : Use → Bool
  | .name _ => false
  | _ => true

def iface : Interface Decl :=
  .direct Use Answer Nat Decl.answer compiledIn Decl.run

/-! ## The layout is that of `AbiLean.Layout` -/

theorem alignUp_bits (n a : Nat) : alignUp (8 * n) (8 * a) = 8 * alignUp n a := by
  unfold alignUp
  rcases Nat.eq_zero_or_pos a with rfl | ha
  · simp
  have e : (8 * n + 8 * a - 1) / (8 * a) = (n + a - 1) / a := by
    rw [← Nat.div_div_eq_div_mul]
    congr 1
    omega
  rw [e, Nat.mul_left_comm]

/-- **For every record without bit-fields the bit layout is eight times the
byte layout** of the proved C model. -/
theorem place_plain (ms : List Member) (plain : ∀ m ∈ ms, m.bits = none) (e : Nat) :
    (placeFrom false (8 * e) ms).map (·.2) =
      (Layout.offsetsFrom e (ms.map Member.ftype)).map (8 * ·) ∧
    endFrom false (8 * e) ms = 8 * Layout.endFrom e (ms.map Member.ftype) := by
  induction ms generalizing e with
  | nil => simp [placeFrom, endFrom, Layout.offsetsFrom, Layout.endFrom]
  | cons m ms ih =>
    have hm := plain m (List.mem_cons_self _ _)
    have rest := ih fun x hx => plain x (List.mem_cons_of_mem _ hx)
    have hs : m.start false (8 * e) = 8 * alignUp e m.align := by
      simp [Member.start, hm, alignUp_bits]
    have hw : m.width = 8 * (m.size * m.count) := by simp [Member.width, hm]
    have next : m.start false (8 * e) + m.width =
        8 * (alignUp e m.align + m.size * m.count) := by rw [hs, hw]; omega
    simp only [placeFrom, endFrom, next, List.map_cons, Layout.offsetsFrom, Layout.endFrom,
      Member.ftype]
    exact ⟨by rw [(rest _).1, hs], (rest _).2⟩

/-- Inserting a member leaves every member before it in place. -/
theorem insert_keeps_prefix (ms : List Member) (t : Member) (k : Nat)
    (plain : ∀ m ∈ ms, m.bits = none) (ht : t.bits = none) (hk : k ≤ ms.length) :
    ((placeFrom false 0 (ms.take k ++ t :: ms.drop k)).map (·.2)).take k =
      ((placeFrom false 0 ms).map (·.2)).take k := by
  have all : ∀ m ∈ ms.take k ++ t :: ms.drop k, m.bits = none := by
    intro m hm
    rcases List.mem_append.mp hm with h | h
    · exact plain m (List.mem_of_mem_take h)
    · rcases List.mem_cons.mp h with rfl | h
      · exact ht
      · exact plain m (List.mem_of_mem_drop h)
  have a := (place_plain _ all 0).1
  have b := (place_plain _ plain 0).1
  simp only [Nat.mul_zero] at a b
  have inserted : (ms.take k ++ t :: ms.drop k).map Member.ftype =
      Layout.insertAt k t.ftype (ms.map Member.ftype) := by
    simp [Layout.insertAt, List.map_take, List.map_drop]
  rw [a, b, inserted, ← List.map_take, ← List.map_take,
    Layout.insert_prefix_unchanged k t.ftype (ms.map Member.ftype) 0 (by simpa using hk)]

/-- Inserting a member at least as large as the next one's alignment moves
that next member, whatever comes before and after. -/
theorem insert_moves_next (t f : Member) (rest : List Member) (e : Nat)
    (ht : t.bits = none) (hf : f.bits = none) (at0 : 0 < t.align) (af0 : 0 < f.align)
    (fits : f.align ≤ t.size * t.count) :
    f.start false (8 * e) < f.start false (t.start false (8 * e) + t.width) := by
  have h := (Layout.insert_moves_next e t.ftype f.ftype (rest.map Member.ftype)
    (by simpa [Member.ftype]) (by simpa [Member.ftype]) (by simpa [Member.ftype])).2.2
  have hs : t.start false (8 * e) + t.width =
      8 * (alignUp e t.align + t.size * t.count) := by
    simp [Member.start, Member.width, ht, alignUp_bits]; omega
  rw [hs]
  simp only [Member.start, hf, Bool.false_eq_true, if_false, alignUp_bits]
  simp only [Member.ftype] at h
  omega

/-! ## What every client sees -/

/-- **A member whose place, width or representation changes breaks every
client that touches it.** -/
theorem moved_member_breaks (o n : Decl) (uses : List Use) (g f : String) (m m' : Member)
    (s s' : Nat) (used : .read g f ∈ uses) (was : o.find f = some (m, s))
    (is : n.find f = some (m', s'))
    (ne : s ≠ s' ∨ m.width ≠ m'.width ∨ m.rep.erased ≠ m'.rep.erased) :
    iface.old o n uses = .breaks := by
  apply direct_breaks _ _ _ o n uses (.read g f) (.place s m.width m.rep.erased) used rfl
  · show (o.find f).map _ = _; rw [was]; rfl
  · show (n.find f).map _ ≠ _
    rw [is]
    intro h
    simp only [Option.map_some', Option.some.injEq, Answer.place.injEq] at h
    obtain ⟨h1, h2, h3⟩ := h
    rcases ne with h | h | h
    · exact h h1.symm
    · exact h h2.symm
    · exact h h3.symm

/-- Removing a member breaks its readers and rejects their source, even when
no other member moves. -/
theorem removed_member (o n : Decl) (uses : List Use) (g f : String) (p : Member × Nat)
    (used : .read g f ∈ uses) (was : o.find f = some p) (gone : n.find f = none)
    (unnamed : n.names g = none) :
    iface.old o n uses = .breaks ∧ iface.new o n uses = .rejects := by
  refine ⟨direct_breaks _ _ _ o n uses (.read g f) (.place p.2 p.1.width p.1.rep.erased) used rfl ?_ ?_,
    iface.ill_formed_use_rejects o n uses (.read g f) used ?_⟩
  · show (o.find f).map _ = _; rw [was]; rfl
  · show (n.find f).map _ ≠ _; rw [gone]; simp
  · show (n.names g).map _ = none; rw [unnamed]; rfl

theorem resized_record_breaks (o n : Decl) (uses : List Use) (used : .store ∈ uses)
    (ne : (n.size, n.align) ≠ (o.size, o.align)) : iface.old o n uses = .breaks :=
  direct_breaks _ _ _ o n uses .store (.extent o.size o.align) used rfl rfl (by
    intro h
    apply ne
    have h := Option.some.inj h
    injection h with a b
    rw [a, b])

/-- A member's name, `const`, `volatile` and access are not layout: an edit
that changes only them keeps every client, for every record. -/
theorem qualifiers_and_access_keep (d : Decl) (g : Member → Member)
    (layout : ∀ m, (g m).means = m.means ∧ (g m).rep = m.rep ∧ (g m).size = m.size ∧
      (g m).align = m.align ∧ (g m).count = m.count ∧ (g m).bits = m.bits)
    (uses : List Use) :
    iface.old d { d with members := d.members.map g } uses = .keeps := by
  have start : ∀ p pos m, (g m).start p pos = m.start p pos := by
    intro p pos m
    obtain ⟨-, -, hs, ha, -, hb⟩ := layout m
    simp [Member.start, hs, ha, hb]
  have width : ∀ m, (g m).width = m.width := by
    intro m
    obtain ⟨-, -, hs, -, hc, hb⟩ := layout m
    simp [Member.width, hs, hc, hb]
  have places : ∀ p pos ms, placeFrom p pos (ms.map g) =
      (placeFrom p pos ms).map fun x => (g x.1, x.2) := by
    intro p pos ms
    induction ms generalizing pos with
    | nil => rfl
    | cons m ms ih => simp [placeFrom, start, width, ih]
  have ends : ∀ p pos ms, endFrom p pos (ms.map g) = endFrom p pos ms := by
    intro p pos ms
    induction ms generalizing pos with
    | nil => rfl
    | cons m ms ih => simp [endFrom, start, width, ih]
  have aligned : ({ d with members := d.members.map g } : Decl).align = d.align := by
    have : ∀ (ms : List Member) (a : Nat),
        ((ms.map g).filter fun m => decide (m.bits ≠ some 0)).foldl
          (fun a m => max a (if d.packed then 1 else m.align)) a =
        (ms.filter fun m => decide (m.bits ≠ some 0)).foldl
          (fun a m => max a (if d.packed then 1 else m.align)) a := by
      intro ms
      induction ms with
      | nil => intro a; rfl
      | cons m ms ih =>
        intro a
        obtain ⟨-, -, -, ha, -, hb⟩ := layout m
        by_cases h : m.bits = some 0
        · have h' : (g m).bits = some 0 := hb.trans h
          simpa [h, h'] using ih a
        · have h' : (g m).bits ≠ some 0 := by rw [hb]; exact h
          simpa [h, h', ha] using ih _
    simp only [Decl.align, this]
  have allPlaces : ({ d with members := d.members.map g } : Decl).places =
      d.places.map fun x => (g x.1, x.2) := by
    cases k : d.key <;> simp [Decl.places, k, places]
  have sized : ({ d with members := d.members.map g } : Decl).size = d.size := by
    have u : ∀ (ms : List Member) (a : Nat),
        (ms.map g).foldl (fun a m => max a m.width) a = ms.foldl (fun a m => max a m.width) a := by
      intro ms
      induction ms with
      | nil => intro a; rfl
      | cons m ms ih => intro a; simp [width, ih]
    simp only [Decl.size, aligned, ends, u]
  have found : ∀ f, ({ d with members := d.members.map g } : Decl).find f =
      (d.find f).map fun x => (g x.1, x.2) := by
    intro f
    simp only [Decl.find, allPlaces, List.find?_map]
    congr 2
    funext x
    simp [(layout x.1).1]
  have cls : ∀ m, (g m).rep.cls = m.rep.cls := fun m => by rw [(layout m).2.1]
  have passed : ({ d with members := d.members.map g } : Decl).passing = d.passing := by
    have triv : ({ d with members := d.members.map g } : Decl).trivial = d.trivial := rfl
    simp only [Decl.passing, triv, sized, allPlaces, List.any_map]
    have : ∀ k, (d.places.any ((fun (x : Member × Nat) => match x with
          | (m, s) => decide (m.rep.cls = .integer) && decide (s < 64 * (k + 1)) &&
            decide (64 * k < s + m.width)) ∘ fun x => (g x.1, x.2))) =
        d.places.any fun (x : Member × Nat) => match x with
          | (m, s) => decide (m.rep.cls = .integer) && decide (s < 64 * (k + 1)) &&
            decide (64 * k < s + m.width) := by
      intro k
      congr 1
      funext x
      simp [cls, width]
    simp only [this]
  apply direct_same_keeps
  intro q
  have at' : ∀ f, ((({ d with members := d.members.map g } : Decl).find f).map
      fun (x : Member × Nat) => Answer.place x.2 x.1.width x.1.rep.erased) =
      (d.find f).map fun (x : Member × Nat) => Answer.place x.2 x.1.width x.1.rep.erased := by
    intro f
    rw [found, Option.map_map]
    congr 1
    funext x
    simp [width, (layout x.1).2.1]
  cases q with
  | store => simp only [iface, Decl.answer, sized, aligned]
  | dump => simp only [iface, Decl.answer, sized, aligned]
  | read _ f => exact at' f
  | write _ f => exact at' f
  | readMutable _ _ f => exact at' f
  | byValue => simp only [iface, Decl.answer, passed]
  | name k => rfl
  | call f => rfl

end AbiLean.ApiBasis.Record
