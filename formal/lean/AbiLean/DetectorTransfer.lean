import AbiLean.CompatibilityBasis

/- D2: one already matched field and one synthetic corruption. No claim
   about extraction, Python execution, other findings or policy. -/
namespace AbiLean.DetectorTransfer

structure Probe where
  field : FieldEvidence
  oldSigned : Bool
  newSigned : Bool

/-- D1 drops offset findings on a simultaneous change of signedness. -/
def masked (p : Probe) : Bool :=
  fires p.field && (p.oldSigned == p.newSigned)

def detected (p : Probe) : Prop := masked p ≠ fires p.field

theorem detected_iff (p : Probe) :
    detected p ↔ fires p.field = true ∧ p.oldSigned ≠ p.newSigned := by
  unfold detected masked
  cases fires p.field <;> simp

/-- Equal evidence alone cannot preserve detection even for a fixed owner. -/
theorem needs_context (f : FieldEvidence) (moved : fires f = true) :
    detected ⟨f, false, true⟩ ∧ ¬detected ⟨f, false, false⟩ := by
  simp [detected_iff, moved]

def key (p : Probe) := (p.field, p.oldSigned != p.newSigned)

theorem transfers (a b : Probe) (same : key a = key b) : detected a ↔ detected b := by
  have fields := congrArg Prod.fst same
  have changes := congrArg Prod.snd same
  change a.field = b.field at fields
  change (a.oldSigned != a.newSigned) = (b.oldSigned != b.newSigned) at changes
  have equiv : (a.oldSigned ≠ a.newSigned) ↔ (b.oldSigned ≠ b.newSigned) := by
    simpa using congrArg (fun x : Bool => x = true) changes
  rw [detected_iff, detected_iff, fields, equiv]

theorem retains (feasible : Probe → Prop) (selected : List Probe)
    (valid : ∀ p ∈ selected, feasible p)
    (covers : ∀ p, feasible p → ∃ r ∈ selected, key r = key p) :
    (∃ p, feasible p ∧ detected p) ↔ (∃ r ∈ selected, detected r) :=
  CompatibilityBasis.retains_faults feasible key (fun _ : Unit => detected)
    selected valid covers (fun _ _ _ _ _ same => (transfers _ _ same).mpr) ()

end AbiLean.DetectorTransfer
