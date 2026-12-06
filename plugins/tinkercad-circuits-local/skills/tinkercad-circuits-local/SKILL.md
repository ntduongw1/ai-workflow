---
name: tinkercad-circuits-local
description: Build, inspect and test Arduino Uno breadboard circuits with the local netchuu Tinkercad MCP server in Antigravity. Use when the user selects Tinkercad Circuits Local or requests its local circuit workflow.
---

# Tinkercad Circuits Local

Use the tools from the plugin's `tinkercad-circuits-local` MCP server. Do not substitute the earlier Python Tinkercad MCP server when these tools are unavailable. Report that local execution or plugin loading is required.

## Authenticate and identify the target

- Call `tinkercad_status` once at task start. If `signedIn` is false, stop circuit actions and have the user sign in manually through the installed server's login command. Never request, read, export or package passwords, cookies or tokens.
- Open the explicitly requested circuit with `tinkercad_open_circuit`. Use `target="new"` only when creating a new design is within the user's request. Record the returned URL immediately and use that ID to resume after interruption.
- `tinkercad_build_circuit` replaces everything in the open circuit. For an existing design, the user's instruction must authorize replacing its contents. Inspect it first and do not edit other designs. Check the active target against the recorded ID before a build.
- One browser profile belongs to one client process at a time. Finish and release the previous client before switching AI clients. Do not kill another client's browser to acquire the profile.

## Short workflow

1. Use `tinkercad_list_parts` when a part, pin or setting is uncertain. The server supports Arduino Uno, one small breadboard and its known catalog; do not invent parts or silently substitute hardware.
2. Send one complete spec to `tinkercad_build_circuit`, including code when required. Use stable refs, valid breadboard holes and the catalog's friendly settings. Check `errors` is empty and `codeSaved` is true when code was supplied.
3. Read `tinkercad_get_circuit` at the completed-build boundary. Compare actual part refs, properties, pin holes, wire endpoints and code with the intended circuit. A successful build or save flag alone is insufficient. Holes in the same column and board half share a net; opposite halves do not. Rails require explicit power/ground wiring.
4. Call `tinkercad_simulate` with samples and expected behavior. It starts, samples and normally stops the simulator in one call. Compare LED transitions, servo angles, Serial output and `sim_time` with the request; check warnings. Capture one useful `tinkercad_screenshot` when evidence is required.
5. When acceptance requires saved persistence, reopen the same recorded URL without a title argument and read it back. Retain the circuit unless deletion was explicitly requested.

Do not list, reopen, inspect or take screenshots after every successful call. Verify target changes, completed configuration, simulation behavior and saved state. After failure, read the existing target before retrying; never repeat create or placement blindly.

## Specs and measurements

- Hole names are `1a` through `30j`; rows a-e and f-j form separate halves. Rails are `T+`, `T-`, `B+`, `B-`, optionally with a column such as `T-10`. Wire ends also accept `uno.D13`, `uno.GND1` and `ref.pin`.
- For a basic LED: resistor `ref=r1,type=resistor,at=5g,pin=1,angle=90,props={ohms:220}`; LED `ref=led1,type=led,at=9i,pin=anode,angle=180`. Wire Uno D13 to 5i, 10h to T-10, and Uno GND1 to T-1. The resistor spans columns 5 to 9; LED cathode is in column 10. Plan other layouts from actual pin holes.
- `tinkercad_set_code` replaces the sketch; `tinkercad_set_part` changes a named part's supported settings. Read back the saved value/code before accepting the change.
- Simulator samples are scheduled by wall-clock time. Compare the returned `sim_time`; use middle-of-state samples and leave timing margin. Buttons are held for at least 600 ms by the server.
- LED values are screenshot-based brightness estimates. Servo degrees are inferred from the SVG horn rotation. These are simulator observations, not voltage/current measurements or physical sensor readings. Do not report theoretical values as measured values.

## Known limits

The server uses Tinkercad internals and can break after website changes. It has no complete build rollback. Some save/update flags are computed before persisted readback; verify through get_circuit and reopen. A simulation error may interrupt normal cleanup; do not claim it stopped without observing the current UI. Tool `tinkercad_screenshot` can show Start Simulation when stopped. Never relabel an unverified result as PASS.

This package reuses the existing server and profile on this Windows machine. It does not host a remote endpoint or make local tools available to cloud-only execution. Keep host approval controls unchanged and report failures, retries and any work outside MCP separately.
