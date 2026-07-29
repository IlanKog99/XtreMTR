' Go-TR launcher — runs the app with no console window.
' Double-click this, or point a shortcut at it via wscript.exe.
' It cd's to its own folder (where go.mod lives) and runs go hidden.
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh  = CreateObject("WScript.Shell")
sh.CurrentDirectory = fso.GetParentFolderName(WScript.ScriptFullName)
sh.Run "go run -tags desktop,production -ldflags ""-H=windowsgui"" .", 0, False
