Set sh = CreateObject("WScript.Shell")
base = sh.ExpandEnvironmentStrings("%USERPROFILE%") & "\sases"
sh.CurrentDirectory = base
sh.Run """" & base & "\venv312\Scripts\pythonw.exe"" """ & base & "\launcher\launcher.py""", 0, False