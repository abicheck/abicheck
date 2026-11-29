/- Direct C11 call with one int pointer argument. Each Boolean records const
   on the pointed-to int. The result models a constraint-correct call. -/
namespace AbiLean.PointerCall

def accepts (paramConst argConst : Bool) : Bool :=
  paramConst || !argConst

def regression (oldParam newParam arg : Bool) : Bool :=
  accepts oldParam arg && !(accepts newParam arg)

theorem regression_iff (o n a : Bool) :
    regression o n a = true ↔ o = true ∧ n = false ∧ a = true := by
  cases o <;> cases n <;> cases a <;> decide

end AbiLean.PointerCall
