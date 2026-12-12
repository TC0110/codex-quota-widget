Option Explicit
Dim shell, fso, folder, python, script
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
python = "C:\Python311\pythonw.exe"
script = fso.BuildPath(folder, "widget.pyw")
If Not fso.FileExists(python) Then
    MsgBox "Python was not found at " & python & ". Start Widget.vbs requires the correct path to pythonw.exe.", 48, "Codex Usage Widget"
    WScript.Quit 1
End If
shell.CurrentDirectory = folder
shell.Run Chr(34) & python & Chr(34) & " " & Chr(34) & script & Chr(34), 0, False
