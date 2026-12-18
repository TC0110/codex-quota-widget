# Developing the Windows widget

- Before editing, identify observable acceptance criteria and which Windows behavior or fake-server test will demonstrate each one.
- Use `python -B tools/verify.py` for the final check. The suite needs an interactive Windows desktop with Tk. Exercise quota requests through `tests/fake_server.py` or an injected client. The startup scripts modify the user's Windows Startup folder.
- For significant changes, have a fresh read-only reviewer inspect the exact diff against the base revision, acceptance criteria, and test evidence. Resolve findings and rerun verification after edits.
- Give independent parallel writers separate worktrees. Run the full check on their combined changes before handoff.
