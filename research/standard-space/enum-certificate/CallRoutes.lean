import EnumProfiles
namespace EnumProfiles

-- SysV AMD64: this <=8-byte integer-only record goes to MEMORY when
-- its enum field is unaligned. No preceding register arguments here.
def inMemory (p : Profile) : Bool := off p % width p != 0

theorem routeRespectsKey : ∀ p q : Profile,
    key p = key q → inMemory p = inMemory q := by decide

theorem memoryKeys : ∀ p : Profile,
    inMemory p = true ↔ key p = 2 ∨ key p = 4 := by decide

theorem sameRouteDifferentLayout :
    inMemory 0 = inMemory 2 ∧ facts 0 ≠ facts 2 := by decide

end EnumProfiles
