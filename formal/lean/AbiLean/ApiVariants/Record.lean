import AbiLean.ApiVariants.Callable

/-!
# Records and unions with an operand member of any type

A record is a list of members laid out by the psABI. How a client reaches it
decides what else moves with it: the next array element, the member behind it,
the member of a derived class (Itanium C++ ABI 2.4: in the tail padding of a
base that is not POD), or the registers it is passed in.
-/
namespace AbiLean.ApiVariants
open AbiLean.Layout (alignUp)
open AbiLean.ApiBasis (OldClient Rebuilt)

/-- No member needs code to be copied or made: such a class keeps its padding
to itself and may be packed. References are not POD but may be packed. -/
def Ty.packable : Ty → Bool
  | .cls _ ms t _ => t && ms.packable
  | .boxed t | .const t | .array t _ => t.packable
  | .cons a b => a.packable && b.packable
  | _ => true

def Ty.pod : Ty → Bool
  | .cls _ ms t _ => t && ms.pod
  | .boxed t | .const t | .array t _ => t.pod
  | .cons a b => a.pod && b.pod
  | .ref _ | .rref _ => false
  | _ => true

/-- An object can be made without an initializer. -/
def Ty.defaultable : Ty → Bool
  | .cls _ ms t _ => t && ms.defaultable
  | .boxed t | .array t _ => t.defaultable
  | .cons a b => a.defaultable && b.defaultable
  | .ref _ | .rref _ | .const _ => false
  | _ => true

def Ty.assignable : Ty → Bool
  | .cls _ ms _ _ => ms.assignable
  | .boxed t | .array t _ => t.assignable
  | .cons a b => a.assignable && b.assignable
  | .ref _ | .rref _ | .const _ => false
  | _ => true

structure Member where
  /-- What the library keeps there; a rename does not change it. -/
  role : String
  name : String
  type : Ty
  /-- An `aligned` attribute, zero when absent. -/
  aligned : Nat := 0
  deriving DecidableEq, Repr

structure Rec where
  members : List Member
  over : Bool := false
  packed : Bool := false
  aligned : Nat := 1
  visible : Bool := true
  deriving DecidableEq, Repr

def Rec.alignOf (r : Rec) (m : Member) : Nat :=
  max m.aligned (if r.packed && m.type.packable then 1 else m.type.align)

def Rec.align (r : Rec) : Nat := r.members.foldl (fun a m => max a (r.alignOf m)) r.aligned

def placeFrom (align : Member → Nat) : Nat → List Member → List (Member × Nat)
  | _, [] => []
  | s, m :: ms =>
    let o := alignUp s (align m)
    (m, o) :: placeFrom align (o + m.type.size) ms

def Rec.places (r : Rec) : List (Member × Nat) :=
  if r.over then r.members.map (·, 0) else placeFrom r.alignOf 0 r.members

/-- Where the last member ends. -/
def Rec.stop (r : Rec) : Nat := r.places.foldl (fun e (m, o) => max e (o + m.type.size)) 0
def Rec.size (r : Rec) : Nat := alignUp r.stop r.align
def Rec.pod (r : Rec) : Bool := r.members.all (·.type.pod)

def Rec.pass (r : Rec) : Pass :=
  passing (r.members.all (·.type.trivial))
    { stop := r.size, align := r.align
      scalars := r.places.flatMap fun (m, o) =>
        m.type.laid.scalars.map fun (at', z, s) => (o + at', z, s) }

/-- What two programs share when they reach a record in one way. -/
structure View where
  size : Nat
  align : Nat
  tail : Nat
  places : List (String × Nat × Ty)
  pass : Option Pass
  deriving DecidableEq, Repr

def Rec.view (r : Rec) (reach : String) (reads : List String) : View :=
  let at' (base : Nat) := (r.places.filter fun p => reads.contains p.1.role).map
    fun (m, o) => (m.role, base + o, m.type.meaning)
  let around (tail base : Nat) : View :=
    ⟨alignUp (alignUp tail 4 + 4) (max r.align 4), max r.align 4, alignUp tail 4, at' base, none⟩
  match reach with
  | "element" => around (2 * r.size) r.size
  | "member" | "template_argument" => around r.size 0
  | "base" => around (if r.pod then r.size else r.stop) 0
  | "parameter" | "result" => ⟨r.size, r.align, 0, at' 0, some r.pass⟩
  | _ => ⟨r.size, r.align, 0, at' 0, none⟩

/-- Every member the old client reads is where it was and means the same. -/
def View.serves (new old : View) : Bool :=
  new.size = old.size && new.align = old.align && new.tail = old.tail && new.pass = old.pass &&
    old.places.all new.places.contains

/-- A difference that a run must show: a place, not only a meaning. -/
def View.shows (new old : View) : Bool :=
  new.size ≠ old.size || new.tail ≠ old.tail || new.pass ≠ old.pass ||
    old.places.any fun (role, o, t) =>
      match new.places.find? fun p => p.1 = role with
      | some (_, o', u) => (o ≠ o' && t ≠ .nullp) || !loose t u
      | none => t ≠ .nullp

/-- `keyed`: the client writes the record's name, which C does with its key. -/
def Rec.reads (cxx keyed : Bool) (old new : Rec) (reads : List String) (writes : Bool) :
    Rebuilt :=
  let seen := (old.members.filter fun m => reads.contains m.role).map fun m =>
    match new.members.find? fun n => n.name = m.name with
    | none => none
    | some n => if writes && m.role = "m" && !n.type.assignable then none
      else match n.type, m.type with
        -- The client goes through every element the header declares.
        | .array a n, .array b k => if n = k then readBack cxx (.array a n) (.array b k)
            else init cxx a b
        | t, u => readBack cxx t u
  if !new.visible || (keyed && old.over ≠ new.over) || seen.any Option.isNone then .rejects
  else if seen.all (· = some true) then .accepts else .differs

def reaches (cxx over : Bool) : List String :=
  ["object", "element", "member", "parameter"] ++ if cxx && !over then ["base"] else []

/-- The worst a client sees that uses the record in another way: every reach,
and the operations the implicit special members offer. -/
def Rec.worst (cxx : Bool) (old new : Rec) (reads : List String) : String :=
  let all (r : Rec) (p : Ty → Bool) := r.members.all fun m => p m.type
  if (reaches cxx old.over).any fun reach =>
      !(new.view reach reads).serves (old.view reach reads) then "breaks"
  else if (all old Ty.defaultable && !all new Ty.defaultable) ||
      (all old Ty.assignable && !all new Ty.assignable) ||
      -- `= {v}` initializes the first member of a union.
      (old.over && (old.members.head?.map (·.role)) ≠ (new.members.head?.map (·.role)))
    then "rejects"
  else "accepts"

def changed (cxx : Bool) (reach : String) (old new : Rec) (reads : List String)
    (writes : Bool := false) : Outcome :=
  let before := old.view reach reads
  let after := new.view reach reads
  { old := if after.serves before then .keeps else .breaks
    shown := after.shows before
    rebuilt := old.reads cxx (!cxx && ["object", "parameter", "result"].contains reach)
      new reads writes
    others := old.worst cxx new reads }

/-! ## Rules for every operand type -/

theorem same_view_keeps (cxx : Bool) (reach : String) (old new : Rec) (reads : List String)
    (w : Bool) (h : new.view reach reads = old.view reach reads) :
    (changed cxx reach old new reads w).old = .keeps := by
  simp [changed, h, View.serves]

/-- A record of another size breaks every client, however it is reached
directly: its arrays have another stride. -/
theorem resized_breaks (cxx : Bool) (old new : Rec) (reads : List String) (w : Bool)
    (h : new.size ≠ old.size) : (changed cxx "object" old new reads w).old = .breaks := by
  simp [changed, View.serves, Rec.view, h]

/-- **Withdrawing a definition moves nothing**, for every record and reach. -/
theorem withdrawn_keeps (cxx : Bool) (reach : String) (r : Rec) (reads : List String) :
    (changed cxx reach r { r with visible := false } reads).old = .keeps ∧
      (changed cxx reach r { r with visible := false } reads).rebuilt = .rejects := by
  constructor
  · apply same_view_keeps; rfl
  · simp [changed, Rec.reads]

/-- A member of a union is at offset zero, whatever its type. -/
theorem union_member_at_zero (r : Rec) (h : r.over = true) (m : Member) (o : Nat)
    (hm : (m, o) ∈ r.places) : o = 0 := by
  simp only [Rec.places, h, if_true, List.mem_map, Prod.mk.injEq] at hm
  obtain ⟨_, _, _, rfl⟩ := hm
  rfl

/-- **An inserted first member moves the next one**, for every operand that
is not empty: the member behind it starts where the operand ends or later. -/
theorem inserted_head_moves (r : Rec) (t f : Member) (rest : List Member)
    (struct : r.over = false) (size : 0 < t.type.size) (af : 0 < r.alignOf f)
    (members : r.members = t :: f :: rest) :
    ∃ o, 0 < o ∧ (r.places)[1]? = some (f, o) := by
  refine ⟨alignUp (alignUp 0 (r.alignOf t) + t.type.size) (r.alignOf f), ?_, ?_⟩
  · unfold alignUp
    exact Nat.mul_pos ((Nat.le_div_iff_mul_le af).mpr (by omega)) af
  · simp [Rec.places, struct, members, placeFrom]

/-! ## The scheduled edits -/

def number (name : String) : Member := ⟨name, name, .int, 0⟩
def small (name : String) : Member := ⟨name, name, .num "char" (.sint 1), 0⟩

/-- Neighbours whose padding holds an operand of this size. -/
def roomy (t : Ty) (name : String) : Member :=
  let need := max t.size t.align
  if need ≤ 4 then ⟨name, name, .long, 0⟩
  else if need ≤ 8 then ⟨name, name, .num "ldouble" .extended, 0⟩
  else ⟨name, name, .long, 64⟩

def Case.recordEdit (c : Case) (a b : Ty) : Option (Rec × Rec × List String × Bool) :=
  let m : Member := ⟨"m", "m", a, 0⟩
  let A := number "a"
  let B := number "b"
  let s := small "b"
  let first := roomy a "a"
  let last := roomy a "c"
  let whole : Rec := { members := [A, m, B] }
  let insert (old new : List Member) :=
    some ({ members := old : Rec }, { members := new : Rec }, old.map (·.role), false)
  let remove (new old : List Member) :=
    some ({ members := old : Rec }, { members := new : Rec }, old.map (·.role), false)
  let modify (old new : Rec) := some (old, new, old.members.map (·.role), false)
  let pow (n : Nat) := ([8, 16, 32, 64, 128].find? (n ≤ ·)).getD 256
  let arrays (n k : Nat) (aligned : Nat) :=
    let r (count : Nat) : Rec := { members := [{ m with type := .array a count }, { B with aligned }] }
    modify (r n) (r k)
  match c.edit with
  | "insert_head_shifts" => insert [A, B] [m, A, B]
  | "insert_middle_shifts" => insert [A, B] [A, m, B]
  | "insert_tail_shifts" => insert [A, B] [A, B, m]
  | "insert_middle_absorbed" => insert [s, last] [s, m, last]
  | "insert_tail_absorbed" => insert [first, s] [first, s, m]
  | "remove_head_shifts" => remove [A, B] [m, A, B]
  | "remove_middle_shifts" => remove [A, B] [A, m, B]
  | "remove_tail_shifts" => remove [A, B] [A, B, m]
  | "remove_middle_absorbed" => remove [s, last] [s, m, last]
  | "remove_tail_absorbed" => remove [first, s] [first, s, m]
  | "retype_grows" | "retype_shrinks" | "retype_same_layout" =>
    modify whole { members := [A, { m with type := b }, B] }
  | "retype_align_only" =>
    modify { members := [small "s", m] } { members := [small "s", { m with aligned := 2 * a.align }] }
  | "member_rename" => modify whole { members := [A, { m with name := "k" }, B] }
  | "reorder" => modify whole { members := [m, A, B] }
  | "member_cv_change" =>
    some (whole, { members := [A, { m with type := .const a }, B] }, ["a", "m", "b"], true)
  | "record_opaque" => modify whole { whole with visible := false }
  | "record_kind_change" => some (whole, { whole with over := true }, ["m"], false)
  | "record_align_change" => modify whole { whole with aligned := 64 }
  | "declaration_text_only" => modify whole whole
  | "packing_change" =>
    modify { members := [small "s", m, B] } { members := [small "s", m, B], packed := true }
  | "array_grow_shifts" => arrays 2 6 0
  | "array_shrink_shifts" => arrays 6 2 0
  | "array_grow_absorbed" => arrays 3 4 (pow (4 * a.size))
  | "array_shrink_absorbed" => arrays 4 3 (pow (4 * a.size))
  | _ => none

def Case.unionEdit (c : Case) (a b : Ty) : Option (Rec × Rec × List String × Bool) :=
  let m : Member := ⟨"m", "m", a, 0⟩
  let A := number "a"
  let one : Rec := { members := [A], over := true }
  let both : Rec := { members := [A, m], over := true }
  match c.edit with
  | "union_member_added_absorbed" | "union_member_added_grows" => some (one, both, ["a"], false)
  | "union_member_removed_absorbed" | "union_member_removed_shrinks" =>
    some (both, one, ["m"], false)
  | "union_member_retyped_same_size" | "union_member_resized" =>
    some (both, { both with members := [A, { m with type := b }] }, ["m"], false)
  | "union_member_renamed" =>
    some (both, { both with members := [A, { m with name := "k" }] }, ["m"], false)
  | "union_member_reordered" => some (both, { both with members := [m, A] }, ["m"], false)
  | "union_opaque" => some (both, { both with visible := false }, ["m"], false)
  | "union_packing_change" =>
    let pad : Member :=
      ⟨"s", "s", .array (.num "char" (.sint 1)) (max 4 a.size + 1), 0⟩
    let old : Rec := { members := [A, pad, m], over := true }
    some (old, { old with packed := true }, ["m"], false)
  | _ => none

def Case.record (c : Case) (a b : Ty) : Option Outcome :=
  match c.edit with
  | "record_added" | "union_added" => some { old := .keeps, rebuilt := .accepts }
  | "record_removed" | "union_removed" => some { old := .breaks, rebuilt := .rejects }
  | _ => (if c.construct = "union" then c.unionEdit a b else c.recordEdit a b).map
      fun (old, new, reads, writes) =>
        let o := changed c.cxx c.position old new reads writes
        if o.others = "breaks" || elsewhere a b = "accepts" then o
        else { o with others := elsewhere a b }

end AbiLean.ApiVariants
