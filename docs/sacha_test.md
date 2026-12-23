# Sacha — game playtest

Use **Warmastered Steam x64**. Back up your save; use spare manual slots. Do not connect AP or change the world. Run `python -m tools dashboard` and open [Playtest](http://127.0.0.1:8765/test). Keep this tab open; the Mapping tools link opens a separate tab. If WAR is missing, install it from Location Checks → Identify from Saves in the developer dashboard.

| Test | Action | Evidence |
|---|---|---|
| 1. Select | Filter by region/name and choose the physical chest you will test. The catalog includes deferred/local entries and shows which have an identity. | Catalog revision, exact name and AP ID. |
| 2. DLL injection | Open **DLL checks** and click **First injection** before starting anything. In Mapping tools → DLL LAB select TEST (not LIVE), build if needed, start host, launch game, inject. Collect DLL evidence. | Injection PID, host PID, hello, raw logs. Do not use SIMULATE. |
| 3. Idle control | In **DLL checks** choose **Idle control**; in **Live memory** choose **Idle control** for an identified chest. Wait without opening it; compare RAM and collect DLL evidence. | Candidate counts and raw observations (not confirmed flags). |
| 4. Open | Save before opening. Choose **Open chest** in DLL checks; in Live memory choose **Open chest** if identified. Open only this chest. Save in another slot, in Chest saves click Before / After slot buttons then **Check chest opened**; click **Compare memory now** and **Collect evidence now** in their respective panels. | Save identity, before/after flags, changed flags, RAM bytes, DLL candidate events. |
| 5. Another chest | Repeat for Hotel chest 1/2 and at least one non-hotel chest. Unidentified chests still produce save candidates; RAM remains unavailable until mapped. | Separate evidence for each selected chest. |
| 6. Souls | Open **Soul balance**, enter HUD count and click **Start session**, then use the distinct Earned, Spent, Idle and Reloaded action buttons with actual counts. | HUD vs live read and session identity. Two readings are shown: the old pointer path and the new symbol table path. |
| 7. Restart | Save, fully exit to desktop, relaunch, load save; click **Restarted game** with the new HUD count. Click **Restart and reinject** in DLL checks before reinjecting DLL in TEST; collect evidence. | New process session, fresh injection receipts and logs. |
| 8. Symbol table | Open **Symbol table** and click **Check my game build**. The game does not need to run. | Game build hash and whether our function addresses fit it. |
| 9. Report | Add notes (game version, reboot, issues, skipped tests) and **Copy complete report**. Send the text. | Timestamped structured evidence; no save files needed. |

**MATCH** applies only to an identified save flag or manually entered HUD comparison. **MISMATCH** means the observed value differed. **UNTESTED** means missing identity/layer/context or an error. RAM candidates and DLL log events are observations, not proof of live detection or AP delivery. An injection receipt without a fresh hello does not establish a working DLL connection. Repeat with an unrelated action / already-open chest to check false positives. Never reuse a RAM baseline across a game restart.

For an unmapped chest, send the candidate flags rather than guessing the identity. A developer can use SAVE DIFF to establish the mapping, then repeat RAM/DLL observation. Keep the dashboard running throughout.
