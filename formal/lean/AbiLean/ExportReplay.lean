/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ExportAdapter
import AbiLean.ExportBoundary

/-! Replay conclusions over untrusted ELF files and native exit values.
A missing value means a failed binding. For a successful binding we
compare both the observed EAX and whether its load was inside the symbol.
The source positions and ELF summaries must pass separate checks. -/
namespace AbiLean.ExportReplay
open ExportBuild ExportLink ExportMemory ExportLoss
open ExportBoundary (Preserves)
open DsoLoad (Bytes)

def Adapted (client file : Bytes) (s : Release) (p : Entry) (f : ExportAdapter.Files) :=
  Admitted client file s p ∧ ExportAdapter.Corresponds client s.header
    p.head.need.name p.head.need.version f

theorem admit_files {client file : Bytes} {s : Release} {p : Entry} {f : ExportAdapter.Files}
    (app : scanApp s.app = some p.head) (lib : scanLib s.lib = some p.body)
    (src : RecordSource.derive client s.header = some p.row)
    (same : Agrees file p.row p.head p.body)
    (templates : ExportAdapter.check client s.header p.head.need.name p.head.need.version f = true) :
    Adapted client file s p f :=
  ⟨⟨RecordSource.derive_iff.mp src,scanApp_iff.mp app,scanLib_iff.mp lib,same⟩,
    ExportAdapter.check_iff.mp templates⟩

/-- Uncoupled inputs can all be valid while their combination fails
admission. No observation of the new execution is needed to reject it. -/
theorem inconsistent {client file : Bytes} {s t u : Release} {p q w : Entry}
    (src : Admitted client file s p) (app : Admitted client file t q)
    (lib : Admitted client file u w) (bad : ¬ Agrees file p.row q.head w.body) :
    matchFiles client file ⟨s.header,t.app,u.lib⟩ = none := by
  simp [matchFiles,RecordSource.derive_iff.mpr src.source,
    scanApp_iff.mpr app.caller,scanLib_iff.mpr lib.provider,bad]

structure Receipt where
  baseline : Nat
  mixed : Option Nat
  rebuilt : Nat
  binaryLoss : Option Cause
  frozenLoss : Option Cause
  rebuiltLoss : Option Cause
  deriving DecidableEq, Repr

def captures (x : Input) (r : Report) : Receipt :=
  let address := r.replacement.body.offer.address + r.old.head.off
  ⟨r.old.row.value.toNat,
    if Matches r.old.head r.replacement.body then some (pageValue x.replacement.lib address)
    else none,
    r.replacement.row.value.toNat,
    diagnose r .binary,diagnose r .frozenBehavior,diagnose r .rebuiltBehavior⟩

def Physical (x : Input) : Option Nat → Prop
  | none => ¬ Linked x.old.app x.file x.replacement.lib (fun _ _ _ _ _ => True)
  | some n => Linked x.old.app x.file x.replacement.lib (Seen n (n%256))

def Mixed (x : Input) (v : Option Nat) (binary : Option Cause) : Prop :=
  match v, binary with
  | some n, none => Returns x.old.app x.file x.replacement.lib n
  | _, _ => ¬ ∃ n, Returns x.old.app x.file x.replacement.lib n

def Verified (x : Input) (r : Report) (rec : Receipt) :=
  Checks x r ∧
  Returns x.old.app x.file x.old.lib rec.baseline ∧
  Physical x rec.mixed ∧ Mixed x rec.mixed rec.binaryLoss ∧
  Returns x.replacement.app x.file x.replacement.lib rec.rebuilt ∧
  diagnose r .source = none ∧ diagnose r .binary = rec.binaryLoss ∧
  diagnose r .frozenBehavior = rec.frozenLoss ∧ diagnose r .rebuiltBehavior = rec.rebuiltLoss

variable {x : Input} {r : Report} {rec : Receipt}

theorem validate (ok : Checks x r)
    (fits : r.replacement.body.offer.address + r.old.head.off + 4 ≤ 4096)
    (measured : captures x r = rec) : Verified x r rec := by
  subst rec
  refine ⟨ok,(execution ok.1 _).mpr rfl,?_,?_,(execution ok.2 _).mpr rfl,rfl,rfl,rfl,rfl⟩
  · simp only [captures]
    split
    · exact (ExportLink.physical ok.1 ok.2 fits _ _).mpr ⟨by assumption,rfl,rfl⟩
    · exact fun h => by rename_i ne; exact ne ((binds ok.1 ok.2).mp h)
  · have can : diagnose r .binary = none ↔ Linked x.old.app x.file x.replacement.lib Safe :=
      (none_iff ok).trans (and_iff_left rfl)
    have extract (v : Nat) (h : Returns x.old.app x.file x.replacement.lib v) :
        Linked x.old.app x.file x.replacement.lib Safe ∧
        v = pageValue x.replacement.lib (r.replacement.body.offer.address + r.old.head.off) := by
      obtain ⟨c,d,n,e,o,p,u,q,w,k,l,f,g,bound,seen⟩ := h
      exact ⟨⟨_,_,_,_,_,p,u,q,w,k,l,f,g,bound⟩,((ExportLink.physical ok.1 ok.2 fits v _).mp
        ⟨_,_,_,_,_,p,u,q,w,k,l,f,g,seen⟩).2.1⟩
    simp only [captures]
    cases loss : diagnose r .binary with
    | some reason =>
      split <;> exact fun ⟨v,h⟩ => by
        have := can.mpr (extract v h).1
        exact Option.noConfusion (loss.symm.trans this)
    | none =>
      obtain ⟨binding,inside⟩ := (safe_iff ok.1 ok.2).mp (can.mp loss)
      rw [if_pos binding]
      let cell := r.replacement.row.cells[r.old.row.pos]
      have atPos : r.replacement.row.cells[r.old.row.pos]? = some cell :=
        List.getElem?_eq_getElem inside
      have valid := ok.2.source.valid cell (List.mem_of_getElem? atPos)
      have h := (returns_iff ok.1 ok.2 cell.toNat).mpr
        ⟨binding,atPos.trans (congrArg some (Int.toNat_of_nonneg valid.1).symm)⟩
      rw [← (extract _ h).2]
      exact h

theorem Verified.statuses {i j k : Nat} {a b : Option Cause}
    (proof : Verified x r ⟨i,some j,k,none,a,b⟩) :
    ExportBoundary.statuses x (i%256,j%256,k%256) := by
  obtain ⟨_,old,_,mixed,new,_⟩ := proof
  exact ⟨i,j,k,old,mixed,new,rfl⟩

end AbiLean.ExportReplay
