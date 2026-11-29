--------------------------- MODULE PointerCall ---------------------------
VARIABLES oldParam, newParam, arg, phase
vars == <<oldParam, newParam, arg, phase>>
Accepts(p) == p \/ ~arg
Init == /\ oldParam \in BOOLEAN
        /\ newParam \in BOOLEAN
        /\ arg \in BOOLEAN
        /\ phase = "baseline"
Next == /\ UNCHANGED <<oldParam, newParam, arg>>
        /\ CASE phase = "baseline" ->
                  phase' = IF Accepts(oldParam) THEN "upgrade" ELSE "inapplicable"
             [] phase = "upgrade" ->
                  phase' = IF Accepts(newParam) THEN "compatible" ELSE "regressed"
             [] OTHER -> phase' = phase
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Classified == phase \in {"compatible", "regressed", "inapplicable"}
Correct == Classified =>
    /\ (phase = "inapplicable" <=> (~oldParam /\ arg))
    /\ (phase = "regressed" <=> (oldParam /\ ~newParam /\ arg))
Terminates == <>Classified
=============================================================================
