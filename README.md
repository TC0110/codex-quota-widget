# Codex Usage Widget

A Windows taskbar overlay that displays the remaining Codex allowance and reset times. The clock represents the five-hour limit and the calendar represents the weekly limit. The widget displays a single row when only one limit is available.

![Sample readings of 74% remaining for five hours and 37% for the week](docs/stacked-widget.png)

## Requirements and launch

The widget requires Python 3.11 or later with Tkinter, the Microsoft Store edition of Codex and the Codex CLI. Both clients must use the same account. The following commands run from the project directory.

```powershell
codex login
pythonw .\widget.pyw
```

## Operation

The widget requests usage data from the local Codex app server once per minute. Polling pauses and the overlay disappears when the desktop app closes, the computer runs on battery or Energy Saver is active. The background process restores the display when these conditions clear.

Hovering reveals reset times. Dragging changes the position. The context menu provides manual refresh, position reset and exit controls. An asterisk indicates a stale reading.

## Optional startup and testing

The startup scripts and VBS launcher expect `C:\Python311\pythonw.exe`. Other installations require a path adjustment. The scripts `Install Automatic Start.ps1` and `Remove Automatic Start.ps1` manage the sign-in shortcut.

### Development checks

Run `python -B tools/verify.py` from the checkout on a Windows desktop with Python 3.11+, Tk, Git, and Windows PowerShell. It compiles Python sources, parses the PowerShell startup scripts, and runs the full unittest suite with simulated quota responses. The GUI tests create temporary windows. Development checks require neither a Codex login nor startup installation.

For unattended work, set up the [development execution environment](docs/development-isolation.md). Use the same verification command from each worktree.

### GitHub setup for the maintainer

After the workflow is published, open a pull request targeting `main` and confirm that `verify-windows` runs the real Tk tests on the hosted Windows desktop. In the rules for `main`, require pull requests and the successful `verify-windows` check from GitHub Actions, block force pushes and deletion, and review bypass permissions. For a solo maintainer, a required second human approval needs another eligible collaborator. Independently review changes to the verification script and workflow themselves.

This project is independent of OpenAI.
