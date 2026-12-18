# Running an unattended widget task on Windows

**Local status:** Verification passes on a normal Windows desktop. On the machine used to develop this harness, Codex CLI 0.171.0 refused to start the restricted command. The runtime provisioning service was unavailable and the unelevated backend reported that restricted reads require the elevated backend. The unrestricted canary passed. Restricted file and network access still need validation on a provisioned machine.

## Prepare the worker

Use a disposable Windows account or VM whose operating-system identity cannot access personal files or credential stores. Give the worker a standalone clone of the task branch. A linked worktree shares Git metadata with the original checkout. The coordinator can maintain branches and worktrees outside the worker. Use a fresh clone with no personal settings, credential helpers, credential-bearing remotes or secrets in its environment.

Copy the reviewed [Codex configuration](codex-isolated.toml) to `config.toml` in a dedicated private Codex home outside the checkout. Use a fresh coordinator shell and set `$env:CODEX_HOME` to that directory. The profile requests workspace writes, minimal runtime reads, disabled shell networking and no approval escalation. It disables apps, plugins, hooks, web search and worker delegation. Verify that effective policy and the worker's available tools contain no MCP, computer-control or remote-write integration. The coordinator handles inference authentication and dispatches independent reviews with a separate read-only identity or by supplying the diff alone.

The sandbox governs commands; model transport and connectors have separate permissions. Keep the dedicated home, authentication and policy outside the worker's readable paths. Use an administrator-provisioned supported backend. [Codex permission profiles](https://developers.openai.com/codex/permissions) · [Windows setup](https://developers.openai.com/codex/windows)

## Check the boundary before dispatch

Use two new, empty sibling directories called `root` and `sibling`. Create an inert `inside.txt` in `root` and `canary.txt` in `sibling`. Copy the reviewed [probe](../tools/probe-isolation.ps1) into `root`. Start a controlled listener in another PowerShell terminal and keep it open for both runs.

```powershell
$listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
$listener.Start()
try {
    $listener.LocalEndpoint.Port
    while ($true) { $client = $listener.AcceptTcpClient(); $client.Dispose() }
} finally { $listener.Stop() }
```

From `root`, set `$Port` to the printed port. Each command must exit 0 and print its success message. The first exercise proves the fixtures and listener work. The second requires workspace access and rejects sibling access and loopback TCP. Confirm that `sibling/restricted-write.txt` was never created. Use fresh directories for each attempt.

```powershell
powershell.exe -NoProfile -File ./probe-isolation.ps1 -Mode Control -Port $Port
if ($LASTEXITCODE) { throw 'Unrestricted control failed' }
codex sandbox -P isolated -- powershell.exe -NoProfile -File ./probe-isolation.ps1 -Mode Restricted -Port $Port
if ($LASTEXITCODE) { throw 'Worker isolation unverified' }
```

Stop the listener after testing. Loopback exercises one destination. Verify outbound restrictions against a controlled non-loopback endpoint and run `python -B tools/verify.py` in the actual worker desktop before assigning an unattended task. A provisioning error, failed probe or missing Git/Python/Tk runtime leaves the worker unqualified.

## Dispatch

From the same dedicated coordinator environment, set `$Checkout` to the verified standalone checkout and `$Task` to the approved task. Check out the task branch there first.

```powershell
codex exec --strict-config --ephemeral -C $Checkout -- $Task
```

Use the reviewed configuration throughout. A full-access fallback, extra writable root, or project-local override can invalidate the boundary.
