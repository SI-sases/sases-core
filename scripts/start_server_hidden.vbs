Set sh = CreateObject("WScript.Shell")
base = sh.ExpandEnvironmentStrings("%USERPROFILE%") & "\sases"
sh.CurrentDirectory = base
sh.Run """" & base & "\venv312\Scripts\pythonw.exe"" """ & base & "\scripts\run_forever.py""", 0, False