/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ApiVariants.Record

/- The probes keep the surrounding class, data members, public entry points
   and initialization code fixed. No type name being renamed occurs in a
   mangled export. The client needs both member access and the old explicit
   pointee spelling. [class.access], [basic.lookup], C17 §6.5.1. -/
namespace AbiLean.ApiVariants.RecordNames

structure Use where
  publicMember : Bool
  target : String

def exposed : Use := ⟨true, "VTarget"⟩
def hidden : Use := ⟨false, "VTarget"⟩
def renamed : Use := ⟨true, "VSubject"⟩

def payload (t : Ty) (u : Use) :=
  Ty.ptr (.cls u.target (.cons t .none) t.trivial false)

/-- Access specifiers do not participate in the layout of the sole
    member. A different name of the pointed-to class does not change
    the pointer or the interpretation of its payload. -/
theorem pointer_preserved (t : Ty) (a b : Use) :
    (payload t a).meaning = (payload t b).meaning ∧
    (payload t a).laid = (payload t b).laid := by
  simp [payload, Ty.meaning, Ty.laid, Ty.lay]

def field (indirect : Bool) (t : Ty) (u : Use) :=
  if indirect then payload t u else t

theorem member_preserved (i : Bool) (t : Ty) (a b : Use) :
    (field i t a).meaning = (field i t b).meaning ∧
    (field i t a).laid = (field i t b).laid := by
  cases i
  · exact ⟨rfl, rfl⟩
  · exact pointer_preserved t a b

def observe (i : Bool) (t : Ty) (a b : Use) : Outcome :=
  { old := if (field i t a).meaning = (field i t b).meaning then .keeps else .breaks
    rebuilt := if b.publicMember && (!i || a.target = b.target) then .accepts else .rejects }

theorem source_only (t : Ty) (i : Bool) :
    let u := if i then renamed else hidden
    (observe i t exposed u).old = .keeps ∧
    (observe i t exposed u).rebuilt = .rejects := by
  cases i <;> simp [observe, field, exposed, hidden, renamed, payload, Ty.meaning]

end AbiLean.ApiVariants.RecordNames
