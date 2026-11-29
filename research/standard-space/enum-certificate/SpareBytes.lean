import CallRoutes
namespace EnumProfiles

-- Decode equality byte by byte for values 0..255 in little-endian order.
def sourceByte (s : Profile) (v : Fin 256) (spare : Nat → Fin 256) (j : Nat) : Fin 256 :=
  if j = off s then v
  else if off s ≤ j ∧ j < off s + width s then 0 else spare j

def keeps (s d : Profile) (v : Fin 256) (spare : Nat → Fin 256) : Prop :=
  inMemory s = inMemory d ∧ ∀ i : Fin 4, i.val < width d →
    sourceByte s v spare (off d + i.val) = (if i.val = 0 then v else 0)

def sufficient (s d : Profile) : Prop :=
  inMemory s = inMemory d ∧ off s = off d ∧ width d ≤ width s

theorem universalRead (s d : Profile) :
    (∀ v spare, keeps s d v spare) ↔ sufficient s d := by
  constructor
  · intro h
    have test : ∀ a b : Profile, keeps a b 17 (fun _ => 165) → sufficient a b := by
      unfold keeps sufficient
      native_decide
    exact test s d (h 17 _)
  · rintro ⟨route,offset,size⟩ v spare
    refine ⟨route, ?_⟩
    intro i hi
    unfold sourceByte
    rw [offset]
    split <;> split <;> first | rfl | omega | simp_all <;> omega

end EnumProfiles
