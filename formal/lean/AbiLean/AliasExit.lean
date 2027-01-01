/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasContract
import AbiLean.AliasBytes

/-!
# The exit byte of two possibly aliased reads

The client computes a shifted sum. Its exit observes the low nibble
of the first word and the low byte of the second only through their
combined value. Changes in both selected bytes can cancel. A binding
failure or a denied access supplies no successful exit.
-/
namespace AbiLean.AliasExit
open AliasFiles (Host Data)
open AliasModel (Domain Event Seen success)
open AliasContract (Accessible Keeps)
open PageModel (Mode normal policy)
open PageRead (Denial)
open PageImage (byte)
open NeededMachine (result shifted)
open RelayFiles (File)

def KeepsExit (h : Host) (c : Option File) (m : Mode) (s : Nat) : Prop :=
  ∃ x y, Seen h c m (.returned x y s)

def status (x y : Nat) := (y % 256 + 16 * (x % 16)) % 256

theorem exit_eq (x y : Nat) : result x y % 256 = status x y := by
  unfold result shifted status
  omega

inductive Cause where
  | dependency
  | version
  | missingPeer
  | missingSlot
  | slot (why : Denial)
  | first (index : Fin 4) (why : Denial)
  | second (index : Fin 4) (why : Denial)
  | combined
  deriving Repr, DecidableEq

def catalog : List Cause :=
  [.dependency,.version,.missingPeer,.missingSlot,.slot .protectedPage,.slot .unmapped,
   .first 0 .protectedPage,.first 1 .protectedPage,.first 2 .protectedPage,.first 3 .protectedPage,
   .first 0 .unmapped,.first 1 .unmapped,.first 2 .unmapped,.first 3 .unmapped,
   .second 0 .protectedPage,.second 1 .protectedPage,.second 2 .protectedPage,.second 3 .protectedPage,
   .second 0 .unmapped,.second 1 .unmapped,.second 2 .unmapped,.second 3 .unmapped,
   .combined]

theorem size : catalog.length = 23 ∧ catalog.Nodup := by decide

theorem member (k : Cause) : k ∈ catalog := by
  cases k with
  | slot r => cases r <;> decide
  | first i r =>
    cases r
    · exact (show ∀ j : Fin 4, Cause.first j .unmapped ∈ catalog by decide) i
    · exact (show ∀ j : Fin 4, Cause.first j .protectedPage ∈ catalog by decide) i
  | second i r =>
    cases r
    · exact (show ∀ j : Fin 4, Cause.second j .unmapped ∈ catalog by decide) i
    · exact (show ∀ j : Fin 4, Cause.second j .protectedPage ∈ catalog by decide) i
  | _ => decide

/-- The witness compares just the two selected low bytes in each image.
Accessibility includes the graph binding and permissions for both loads. -/
def Combined (h : Host) (old c : Option File) (m : Mode) : Prop :=
  ∃ d t a b a' b', Accessible h old normal d ∧ Accessible h c m t ∧
    byte d.img d.p = some a ∧ byte d.img d.q = some b ∧
    byte t.img t.p = some a' ∧ byte t.img t.q = some b' ∧
    status a.toNat b.toNat ≠ status a'.toNat b'.toNat

private def liftFailure (P : AliasContract.Cause → Prop) (changed : Prop) : Cause → Prop
  | .dependency => P .dependency
  | .version => P .version
  | .missingPeer => P .missingPeer
  | .missingSlot => P .missingSlot
  | .slot r => P (.slot r)
  | .first i r => P (.first i r)
  | .second i r => P (.second i r)
  | .combined => changed

def Witness (h : Host) (old c : Option File) (m : Mode) : Cause → Prop :=
  liftFailure (AliasContract.Witness h old c m) (Combined h old c m)

def At (x y : Nat) (e : Event) : Cause → Prop :=
  liftFailure (AliasContract.At x y e) (match e with
    | .returned z v _ => status x y ≠ status z v
    | _ => False)

instance (x y : Nat) (e : Event) (k : Cause) : Decidable (At x y e k) := by
  cases k <;> unfold At liftFailure <;> first | infer_instance | cases e <;> infer_instance

variable {h : Host} {old c : Option File} {m previous : Mode} {e : Event}
  {d : Data} {p q x y z v s : Nat} {k l : Cause}

theorem normal_of_success (a : Keeps h old previous x y) : Keeps h old normal x y := by
  cases a with
  | ran base eq file bound obs =>
    cases obs with
    | returned _ _ left _ right =>
      exact .ran base eq file bound (.returned rfl
        (by intro i _; simp [policy,normal]) left (by intro i _; simp [policy,normal]) right)

theorem keeps_iff :
    KeepsExit h c m (result x y % 256) ↔
      ∃ z v, Keeps h c m z v ∧ status x y = status z v := by
  constructor
  · rintro ⟨z,v,seen⟩
    have eq : result x y % 256 = result z v % 256 := by
      generalize result x y % 256 = observed at *
      cases seen with
      | ran _ _ _ _ access => cases access; rfl
    refine ⟨z,v,?_,by rwa [exit_eq,exit_eq] at eq⟩
    rw [eq] at seen
    exact seen
  · rintro ⟨z,v,seen,eq⟩
    rw [exit_eq,eq,← exit_eq]
    exact ⟨z,v,seen⟩

private theorem head (ok : DataMemory.load (byte d.img) p 4 = some x) :
    byte d.img p = some (UInt8.ofNat x) :=
  PageRead.load_contains ok 0 (by rw [DataMemory.encode_length]; decide)

private theorem low (x y : Nat) :
    status (UInt8.ofNat x).toNat (UInt8.ofNat y).toNat = status x y := by
  unfold status
  rw [UInt8.toNat_ofNat,UInt8.toNat_ofNat]
  omega

theorem combined_iff (a : Keeps h old previous x y) (b : Keeps h c m z v) :
    Combined h old c m ↔ status x y ≠ status z v := by
  have before := normal_of_success a
  constructor
  · rintro ⟨d,t,_,_,_,_,src,dst,hx,hy,hz,hv,ne⟩
    obtain ⟨left,right⟩ := src.loads before
    obtain ⟨left',right'⟩ := dst.loads b
    cases Option.some.inj ((head left).symm.trans hx)
    cases Option.some.inj ((head right).symm.trans hy)
    cases Option.some.inj ((head left').symm.trans hz)
    cases Option.some.inj ((head right').symm.trans hv)
    simpa only [low] using ne
  · intro ne
    obtain ⟨d,src⟩ := before.accessible
    obtain ⟨t,dst⟩ := b.accessible
    obtain ⟨left,right⟩ := src.loads before
    obtain ⟨left',right'⟩ := dst.loads b
    exact ⟨d,t,_,_,_,_,src,dst,head left,head right,head left',head right',by simpa only [low]⟩

private theorem Combined.success (changed : Combined h old c m) : ∃ z v, Keeps h c m z v := by
  obtain ⟨_,_,_,_,_,_,_,dst,_⟩ := changed
  obtain ⟨z,v,_,_,ok⟩ := dst.returns
  exact ⟨z,v,ok⟩

theorem witness_iff (a : Keeps h old previous x y) (b : Seen h c m e) :
    Witness h old c m k ↔ At x y e k := by
  have prior := normal_of_success a
  cases k with
  | combined =>
    change Combined h old c m ↔ _
    constructor
    · intro changed
      obtain ⟨_,_,ok⟩ := changed.success
      cases b.unique ok
      exact (combined_iff a ok).mp changed
    · cases b with
      | ran base eq file linked access =>
        cases access with
        | returned ptr pass left permit right =>
          exact (combined_iff a (.ran base eq file linked
            (.returned ptr pass left permit right))).mpr
        | _ => exact False.elim
      | _ => exact False.elim
  | _ => simp only [Witness,At,liftFailure,AliasContract.witness_iff prior b]

/-- Only the non-return diagnoses are inherited from the pair contract. -/
private def project : AliasContract.Cause → Cause
  | .dependency => .dependency
  | .version => .version
  | .missingPeer => .missingPeer
  | .missingSlot => .missingSlot
  | .slot r => .slot r
  | .first i r => .first i r
  | .second i r => .second i r
  | .fieldA _ | .fieldB _ => .combined

private theorem At.inherited (hit : At x y e k)
    (fail : ¬ ∃ z v s, e = .returned z v s) :
    ∃ i, AliasContract.At x y e i ∧ project i = k := by
  cases k with
  | dependency => exact ⟨.dependency,hit,rfl⟩
  | version => exact ⟨.version,hit,rfl⟩
  | missingPeer => exact ⟨.missingPeer,hit,rfl⟩
  | missingSlot => exact ⟨.missingSlot,hit,rfl⟩
  | slot r => exact ⟨.slot r,hit,rfl⟩
  | first i r => exact ⟨.first i r,hit,rfl⟩
  | second i r => exact ⟨.second i r,hit,rfl⟩
  | combined =>
    cases e with
    | returned => exact False.elim (fail ⟨_,_,_,rfl⟩)
    | _ => exact False.elim hit

private theorem At.returned (hit : At x y (.returned z v s) k) : k = .combined := by
  cases k <;> first | rfl | exact False.elim hit

theorem At.unique (a : At x y e k) (b : At x y e l) : k = l := by
  by_cases ret : ∃ z v s, e = .returned z v s
  · obtain ⟨_,_,_,rfl⟩ := ret
    exact a.returned.trans b.returned.symm
  · obtain ⟨i,u,rfl⟩ := a.inherited ret
    obtain ⟨j,v,rfl⟩ := b.inherited ret
    exact congrArg project (AliasContract.At.unique u v)

theorem loss (a : Keeps h old previous x y) (dom : Domain h c) :
    ¬ KeepsExit h c m (result x y % 256) ↔ ∃ k ∈ catalog, Witness h old c m k := by
  rw [keeps_iff]
  constructor
  · intro fail
    obtain ⟨e,b⟩ := dom.total m
    have someCause : ∃ k, At x y e k := by
      cases b with
      | absent => exact ⟨.dependency,trivial⟩
      | version => exact ⟨.version,trivial⟩
      | peer => exact ⟨.missingPeer,trivial⟩
      | slot => exact ⟨.missingSlot,trivial⟩
      | ran base eq file linked access =>
        cases access with
        | @slot why _ => exact ⟨.slot why,rfl,rfl,rfl,rfl⟩
        | @first j why _ denied => exact ⟨.first ⟨j,denied.1⟩ why,rfl,rfl,rfl⟩
        | @second _ j why _ _ _ denied => exact ⟨.second ⟨j,denied.1⟩ why,rfl,rfl,rfl⟩
        | @returned z w ptr pass left permit right =>
          have new : Keeps h c m z w :=
            .ran base eq file linked (.returned ptr pass left permit right)
          exact ⟨.combined,fun same => fail ⟨z,w,new,same⟩⟩
    obtain ⟨k,hit⟩ := someCause
    exact ⟨k,member k,(witness_iff a b).mpr hit⟩
  · rintro ⟨k,_,w⟩ ⟨z,v,b,eq⟩
    have hit := (witness_iff a b).mp w
    cases hit.returned
    exact hit eq

theorem unique (a : Keeps h old previous x y) (dom : Domain h c)
    (wk : Witness h old c m k) (wl : Witness h old c m l) : k = l := by
  obtain ⟨_,obs⟩ := dom.total m
  exact At.unique ((witness_iff a obs).mp wk) ((witness_iff a obs).mp wl)

theorem pair_implies_exit (a : Keeps h c m x y) :
    KeepsExit h c m (result x y % 256) := ⟨_,_,a⟩

theorem hidden_iff (_a : Keeps h old previous x y) :
    KeepsExit h c m (result x y % 256) ∧ ¬ Keeps h c m x y ↔
      ∃ z v, Keeps h c m z v ∧ (x,y) ≠ (z,v) ∧ status x y = status z v := by
  rw [keeps_iff]
  constructor
  · rintro ⟨⟨z,v,b,eq⟩,lost⟩
    refine ⟨z,v,b,?_,eq⟩
    intro same
    cases same
    exact lost b
  · rintro ⟨z,v,b,ne,eq⟩
    refine ⟨⟨z,v,b,eq⟩,fun kept => ?_⟩
    cases Seen.unique kept b
    exact ne rfl

/-- For exact aliases the exit byte is multiplication by 17 modulo
256. Its inverse is multiplication by 241. -/
theorem inverse_iff (lt : s < 256) :
    result x x % 256 = s ↔ x % 256 = 241*s % 256 := by
  rw [exit_eq]
  unfold status
  omega

theorem same_address_iff (a : AliasBytes.Joint p 4 p 4 x y)
    (b : AliasBytes.Joint p 4 p 4 z v) :
    result x y % 256 = result z v % 256 ↔ x % 256 = z % 256 := by
  cases (AliasBytes.same.mp a).2
  cases (AliasBytes.same.mp b).2
  have lt : result z z % 256 < 256 := Nat.mod_lt _ (by decide)
  rw [inverse_iff lt,← (inverse_iff (x := z) lt).mp rfl]

private theorem selected (f : Nat → UInt8) (p : Nat) :
    ∃ x, DataMemory.load (fun i => some (f i)) p 4 = some x ∧ x % 256 = (f p).toNat := by
  obtain ⟨x,ok⟩ := PageRead.load_exists (p := p) (n := 4)
    (mem := fun i => some (f i)) (fun _ _ => Option.some_ne_none _)
  have first : some (f p) = some (UInt8.ofNat x) :=
    PageRead.load_contains ok 0 (by rw [DataMemory.encode_length]; decide)
  have eq := congrArg UInt8.toNat (Option.some.inj first)
  rw [UInt8.toNat_ofNat] at eq
  exact ⟨x,ok,eq.symm⟩

/-- Every exit byte occurs even when both words are identical, for
any separation and any amount of overlap in the shared memory model. -/
theorem uniform_exit (p q : Nat) (lt : s < 256) :
    ∃ x, AliasBytes.Joint p 4 q 4 x x ∧ result x x % 256 = s := by
  let f : Nat → UInt8 := fun _ => UInt8.ofNat (241*s)
  obtain ⟨x,left,hx⟩ := selected f p
  obtain ⟨y,right,_⟩ := selected f q
  cases (DataBytes.load_eq_iff left right).mpr (fun _ _ => rfl)
  exact ⟨x,⟨_,left,right⟩,(inverse_iff lt).mpr (by simpa [f,UInt8.toNat_ofNat] using hx)⟩

theorem all_exits (p q : Nat) (lt : s < 256) :
    ∃ x y, AliasBytes.Joint p 4 q 4 x y ∧ result x y % 256 = s := by
  obtain ⟨x,a,b⟩ := uniform_exit p q lt
  exact ⟨x,x,a,b⟩

/-- At distinct starting addresses both contributions can change while
the exit stays fixed. This includes every proper overlap. -/
theorem cancellation (different : p ≠ q) (lt : s < 256) :
    ∃ x y z v, AliasBytes.Joint p 4 q 4 x y ∧ AliasBytes.Joint p 4 q 4 z v ∧
      x % 16 ≠ z % 16 ∧ y % 256 ≠ v % 256 ∧
      result x y % 256 = s ∧ result z v % 256 = s := by
  let f : Nat → UInt8 := fun i => if i = p then 0 else UInt8.ofNat s
  let g : Nat → UInt8 := fun i => if i = p then 1 else UInt8.ofNat (s+240)
  obtain ⟨x,left,hx⟩ := selected f p
  obtain ⟨y,right,hy⟩ := selected f q
  obtain ⟨z,left',hz⟩ := selected g p
  obtain ⟨v,right',hv⟩ := selected g q
  simp [f,g,Ne.symm different,UInt8.toNat_ofNat] at hx hy hz hv
  refine ⟨x,y,z,v,⟨_,left,right⟩,⟨_,left',right'⟩,?_,?_,?_,?_⟩
  all_goals first | omega | rw [exit_eq]; unfold status; omega

end AbiLean.AliasExit
