@echo off
setlocal EnableExtensions
title MBID Tally installer

rem ------------------------------------------------------------------
rem  Installs mbid_tally so you can run "mbid_tally" from any folder.
rem  Usage:  install.bat [install-folder]
rem  Keep this file in the same folder as mbid_tally.py.
rem ------------------------------------------------------------------

set "SCRIPT_NAME=mbid_tally.py"
set "INSTALL_DIR=C:\Tools\mbid-tally"
if not "%~1"=="" set "INSTALL_DIR=%~1"
set "BIN_DIR=%USERPROFILE%\bin"
set "WRAPPER=%BIN_DIR%\mbid_tally.cmd"
set "SRC=%~dp0%SCRIPT_NAME%"
set "RC=0"

echo.
echo === MBID Tally installer ===
echo Script folder : %INSTALL_DIR%
echo Command folder: %BIN_DIR%
echo.

rem --- 1. Make sure the script is next to this installer ---------------
if not exist "%SRC%" (
    echo [ERROR] Could not find %SCRIPT_NAME% next to install.bat.
    goto :fail
)

rem --- 2. Make sure uv is available -------------------------------------
echo [1/5] Checking for uv...
where uv >nul 2>nul
if errorlevel 1 (
    echo       uv not found, installing it...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    if errorlevel 1 (
        echo [ERROR] The uv installer failed.
        goto :fail
    )
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
    where uv >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] uv was installed but could not be found. Open a new terminal and re-run install.bat.
        goto :fail
    )
) else (
    echo       uv found.
)

rem --- 3. Copy the script into the install folder -----------------------
echo [2/5] Copying %SCRIPT_NAME% to %INSTALL_DIR%...
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"
if not exist "%INSTALL_DIR%" (
    echo [ERROR] Could not create %INSTALL_DIR%. Pick another folder: install.bat "D:\some\folder"
    goto :fail
)
if /i not "%~dp0"=="%INSTALL_DIR%\" (
    copy /y "%SRC%" "%INSTALL_DIR%\%SCRIPT_NAME%" >nul
    if errorlevel 1 (
        echo [ERROR] Could not copy the script.
        goto :fail
    )
)

rem --- 4. Pre-download dependencies so the first real run is fast ------
echo [3/5] Downloading dependencies (mutagen, textual, musicbrainzngs)...
uv run --no-project --with mutagen --with textual --with musicbrainzngs python -c "print('      Dependencies ready.')"
if errorlevel 1 echo       [warning] Could not pre-download dependencies; they will install on first run.

rem --- 5. Create the wrapper command ------------------------------------
echo [4/5] Creating %WRAPPER%...
if not exist "%BIN_DIR%" mkdir "%BIN_DIR%"
>"%WRAPPER%"  echo @echo off
>>"%WRAPPER%" echo uv run --script "%INSTALL_DIR%\%SCRIPT_NAME%" %%*
if not exist "%WRAPPER%" (
    echo [ERROR] Could not create the wrapper.
    goto :fail
)

rem --- 6. Add the command folder to the user PATH -----------------------
echo [5/5] Adding %BIN_DIR% to your user PATH...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t=[IO.File]::ReadAllText('%~f0'); iex $t.Substring($t.LastIndexOf('::PS'+'-BEGIN')+10)"
if errorlevel 1 (
    echo [ERROR] Could not update PATH. Add %BIN_DIR% to your user PATH manually.
    goto :fail
)

echo.
echo Done! Close ALL open terminal and editor windows, open a new terminal
echo in your music folder, and run:
echo.
echo     mbid_tally
echo.
goto :end

:fail
set "RC=1"
echo.
echo Installation did not complete.

:end
echo %cmdcmdline% | find /i "%~nx0" >nul
if not errorlevel 1 pause
exit /b %RC%

::PS-BEGIN
$bin = '%USERPROFILE%\bin'
$key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true)
$raw = $key.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
$parts = @($raw -split ';' | Where-Object { $_ })
$target = [Environment]::ExpandEnvironmentVariables($bin).TrimEnd('\')
$found = $parts | Where-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd('\') -ieq $target }
if ($found) {
    Write-Host '      Already on PATH.'
} else {
    $key.SetValue('Path', (($parts + $bin) -join ';'), [Microsoft.Win32.RegistryValueKind]::ExpandString)
    Write-Host '      Added to PATH.'
}
$key.Close()
# Tell Windows the environment changed so new terminals pick it up
Add-Type -Namespace Win32 -Name Native -MemberDefinition '[DllImport("user32.dll", SetLastError=true, CharSet=CharSet.Auto)] public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam, string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);'
$res = [UIntPtr]::Zero
[void][Win32.Native]::SendMessageTimeout([IntPtr]0xffff, 0x1A, [UIntPtr]::Zero, 'Environment', 2, 5000, [ref]$res)