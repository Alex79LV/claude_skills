(* POU Alarms - one latched alarm of a demo press. *)

(* --- 1. Causes --- *)
IF HmiAge > 20 THEN AlmNo := 1; END_IF;     (* no panel link *)
IF TmoStep THEN AlmNo := 2; END_IF;         (* step time-out *)

(* --- 2. Acknowledge --- *)
IF CmdAck AND NOT TmoStep AND (HmiAge <= 20) THEN AlmNo := 0; END_IF;
CmdAck := FALSE;
CmdStop := FALSE;
