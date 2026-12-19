# Sacha · Hotel smoke test

Use Warmastered **2026 x64** with the dashboard and war save decoder set up. No AP, DLL, world edits or 2016 switch. Back up the save. Use spare manual slots only.

Run `python -m tools dashboard` from the project environment. Click **Playtest** or open [localhost:8765/test](http://127.0.0.1:8765/test). Leave this tab and dashboard running.

1. **Chests** — Save A before both hotel life chests, B after opening only the first, C after the second. Check the active Steam file and click **Refresh slots**. Compare A to B expecting Chest 1, then B to C expecting Chest 2. Each should show MATCH. If you lack a closed checkpoint, skip that pair.
2. **Souls** — Let the HUD settle. Choose Start, enter the count and click **Check now**. Earn souls, choose Earn and repeat with the new count. Both should match.
3. **Restart** — Save, quit to desktop, reopen the game and load that save. Choose Restart and check the HUD again. Expect a match in a new session.
4. **Copy report** and send it back with any skipped step or error. No saves needed. If blocked, send the step and message. No need to repeat the playthrough.

MATCH means that single comparison agreed. MISMATCH means send the result as-is. UNTESTED means no usable evidence. This checks stored chest changes and live soul readings only.
