@echo off
rem Build PetLauncher.exe. Needs only the .NET Framework 4.x compiler (ships with Windows).
setlocal
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" (
  echo [ERROR] csc.exe not found - .NET Framework 4.x is required.
  exit /b 1
)

"%CSC%" /nologo /codepage:65001 /target:winexe /optimize+ /platform:anycpu ^
  /reference:System.Windows.Forms.dll ^
  /win32icon:"%~dp0..\..\apps\pet\pet.ico" ^
  /out:"%~dp0..\..\PetLauncher.exe" "%~dp0PetLauncher.cs"
if errorlevel 1 exit /b 1

echo Built: %~dp0..\..\PetLauncher.exe
endlocal