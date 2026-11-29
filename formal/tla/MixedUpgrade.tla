--------------------------- MODULE MixedUpgrade ---------------------------
EXTENDS Naturals
VARIABLES provider, shim, client, phase, outcome
vars == <<provider,shim,client,phase,outcome>>
Init == /\ provider = 0 /\ shim = 0 /\ client = 0
        /\ phase = "install" /\ outcome = "pending"
Install == /\ phase = "install"
           /\ \/ /\ provider = 0 /\ provider' = 1 /\ UNCHANGED shim
              \/ /\ shim = 0 /\ shim' = 1 /\ UNCHANGED provider
           /\ client' \in {0,1} /\ phase' = "link" /\ outcome' = "pending"
Link == /\ phase = "link" /\ UNCHANGED <<provider,shim,client>>
        /\ IF client = 1 /\ shim = 0
           THEN /\ phase' = "observed" /\ outcome' = "link-failure"
           ELSE /\ phase' = "load" /\ UNCHANGED outcome
Load == /\ phase = "load" /\ UNCHANGED <<provider,shim,client>>
        /\ IF shim # provider
           THEN /\ phase' = "observed" /\ outcome' = "load-failure"
           ELSE /\ phase' = "execute" /\ UNCHANGED outcome
Execute == /\ phase = "execute" /\ phase' = "observed" /\ outcome' = "ran"
           /\ UNCHANGED <<provider,shim,client>>
Resume == /\ phase = "observed" /\ phase' = "install" /\ outcome' = "pending"
          /\ (provider = 0 \/ shim = 0) /\ UNCHANGED <<provider,shim,client>>
Done == phase = "observed" /\ provider = 1 /\ shim = 1
Next == Install \/ Link \/ Load \/ Execute \/ Resume \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Correct == phase = "observed" =>
    outcome = (IF client > shim THEN "link-failure"
               ELSE IF provider # shim THEN "load-failure" ELSE "ran")
Terminates == <>Done
===========================================================================
