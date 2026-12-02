Set shell = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
folder = fs.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = folder
shell.Run """C:\Users\jaime\AppData\Local\Programs\Python\Python313\pythonw.exe"" -B """ & folder & "\app.py""", 1, False
