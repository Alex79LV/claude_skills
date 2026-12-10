(* POU Safety - power and permissions of a demo press. Invented example, not a real machine. *)

(* --- 1. Stop and guard --- *)
StopReq := NOT Di_S1 OR CmdStop;            (* Stop is normally closed *)
PermRun := Di_K1 AND Di_B9 AND NOT StopReq AND (AlmNo = 0);

(* --- 2. Panel link --- *)
IF HmiLife <> HmiLifePrev THEN
    HmiLifePrev := HmiLife;
    HmiAge := 0;
ELSIF Tick100 THEN
    HmiAge := HmiAge + 1;
END_IF;
