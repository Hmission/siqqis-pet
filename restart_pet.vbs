' 硅炁桌宠 · 无控制台启动器（双击即用，不弹黑窗）
Option Explicit
Dim sh, fso, root, script, cmd, rc
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
script = root & "\scripts\restart_pet.ps1"
sh.CurrentDirectory = root
' 0 = 隐藏窗口；True = 等脚本跑完再看退出码
cmd = "powershell -NoProfile -ExecutionPolicy Bypass -File """ & script & """"
rc = sh.Run(cmd, 0, True)
If rc <> 0 Then
  MsgBox "桌宠重启失败（退出码 " & rc & "）。" & vbCrLf & vbCrLf & _
         "排查：在项目目录手动跑一次，看红字：" & vbCrLf & _
         "  powershell -ExecutionPolicy Bypass -File scripts\restart_pet.ps1", 16, "硅炁桌宠"
End If
