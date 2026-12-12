' 硅炁桌宠 · 无控制台启动器（双击即用，不弹黑窗）
Option Explicit
Dim sh, fso, root, script, cmd, rc, f, log, q
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
script = root & "\scripts\restart_pet.ps1"
log = root & "\tmp\launcher.log"
q = Chr(34)
sh.CurrentDirectory = root
cmd = "powershell -NoProfile -ExecutionPolicy Bypass -File " & q & script & q & " -StartOnly"
rc = sh.Run(cmd, 0, True)
If rc <> 0 Then
  On Error Resume Next
  Set f = fso.OpenTextFile(log, 8, True)
  If Err.Number = 0 Then
    f.WriteLine Now & "  启动失败 rc=" & rc
    f.Close
  End If
  On Error Goto 0
  MsgBox "桌宠启动失败（退出码 " & rc & "）。" & vbCrLf & vbCrLf & _
         "排查：在项目目录手动跑一次，看红字：" & vbCrLf & _
         "  powershell -ExecutionPolicy Bypass -File scripts\restart_pet.ps1 -StartOnly", 16, "硅炁桌宠"
End If
