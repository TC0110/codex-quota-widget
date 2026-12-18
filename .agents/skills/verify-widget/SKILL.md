---
name: verify-widget
description: Select and run the Windows quota widget checks and diagnose Tk, power, placement, and Codex stdio test failures.
---

Run focused tests while iterating. From the repository root, for example:

```powershell
python -B -m unittest discover -s tests -p test_hover.py -v
```

Choose `test_adaptive_layout.py` for quota-window transitions, `test_hover.py` for hit testing, and `test_power_status.py` for suspend and resume. `test_widget.py` covers the stdio client, privacy, scheduling, and taskbar placement.

For a transport failure, reproduce it with the synthetic subprocess in `tests/fake_server.py`. For a Tk or Win32 failure, check the desktop session, Tcl/Tk installation, and native window behavior. A signed-in CLI and the Startup installer are outside the test path.

Finish with `python -B tools/verify.py` on Windows. Report the test count, exit status, and any behavior that still requires a real desktop check.
