(* POU Cycle - work cycle of a demo press. *)

(* --- 1. Steps --- *)
IF NOT PermRun THEN
    PrStep := 0;
END_IF;
IF Tick100 THEN StepT := StepT + 1; END_IF;
CASE PrStep OF
    0:  (* wait for Start *)
        Do_Q1 := FALSE;
        Do_Q2 := FALSE;
        IF PermRun AND (Di_S2 OR CmdStart) THEN PrStep := 10; StepT := 0; END_IF;
    10: (* clamp forward *)
        Do_Q1 := TRUE;
        IF Di_B1 THEN PrStep := 20; StepT := 0; END_IF;
    20: (* press *)
        Do_Q2 := TRUE;
        IF StepT >= SetPressT THEN PrStep := 30; StepT := 0; END_IF;
    30: (* ram back, then release *)
        Do_Q2 := FALSE;
        IF Di_B2 THEN
            Parts := Parts + 1;
            PrStep := 0;
        END_IF;
END_CASE;

(* --- 2. Watchdog --- *)
TmoStep := (PrStep > 0) AND (StepT > 100);
StepNo := PrStep;
CmdStart := FALSE;
