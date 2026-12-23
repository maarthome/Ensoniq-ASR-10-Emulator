@echo off
rem Reads Ensoniq EPS / EPS-16+ / ASR-10 floppies on a PC with a real internal floppy
rem drive, using SAMdisk and the fdrawcmd.sys driver. Windows 2000 / XP / 7 / 10 / 11.
rem
rem   read-ensoniq-CLAUDE.bat AD-003          one disk, written to AD-003.img
rem   read-ensoniq-CLAUDE.bat AD-003 b:       the same, from drive B:
rem   read-ensoniq-CLAUDE.bat                 asks for each disk in turn
rem
rem An Ensoniq HD disk holds 20 sectors a track where a PC disk holds 18, so the first
rem pass probes each track to find out how many there are rather than assuming; the
rem second flattens the result into a plain image the ASR-10 tools read.
setlocal

set DRV=%~2
if "%DRV%"=="" set DRV=a:

rem "where" is not on Windows XP, so this asks SAMdisk itself: a command cmd.exe cannot
rem find comes back as 9009, which tells missing-from-PATH apart from any SAMdisk error.
samdisk --version >nul 2>&1
if errorlevel 9009 (
  echo.
  echo SAMdisk is not on the PATH. Put SAMdisk.exe in this folder, or add it to PATH,
  echo and install fdrawcmd.sys first - without that driver SAMdisk cannot touch a real
  echo floppy drive at all. Both are at simonowen.com.
  echo.
  goto done
)

if not "%~1"=="" (
  call :one "%~1"
  goto done
)

echo.
echo Reading Ensoniq floppies from %DRV%. Put a disk in, type the name to save it
echo under, and press Enter. Press Enter on its own when you have finished.
echo.
:loop
set NAME=
set /p NAME=disk name (Enter to stop): 
if "%NAME%"=="" goto done
call :one "%NAME%"
echo.
goto loop

:one
set DISK=%~1
echo.
echo === %DISK% ===
echo Pass 1 of 2: reading every track and working out how many sectors it holds.
echo              A minute or two. Noise from the drive is normal.
samdisk %DRV% "%DISK%.dsk" -c80 -h2
if errorlevel 1 goto readfail
echo Pass 2 of 2: flattening that into a plain image.
samdisk "%DISK%.dsk" "%DISK%.img"
if errorlevel 1 goto readfail

set BYTES=0
for %%A in ("%DISK%.img") do set BYTES=%%~zA
set VERDICT=no
if "%BYTES%"=="1638400" set VERDICT=hd
if "%BYTES%"=="819200" set VERDICT=dd
echo.
echo wrote %DISK%.img, %BYTES% bytes
if "%VERDICT%"=="hd" echo   a whole ASR-10 high density disk, 1600 KB, 3200 sectors. Good.
if "%VERDICT%"=="dd" echo   a whole EPS double density disk, 800 KB, 1600 sectors. Good.
if "%VERDICT%"=="no" echo   NOT a whole disk. Some tracks did not read. Try the disk again,
if "%VERDICT%"=="no" echo   and keep both tries: ensoniq_merge-CLAUDE.py combines them.
echo   %DISK%.dsk is kept as well - it records which sectors were trouble.
goto :eof

:readfail
echo.
echo SAMdisk could not read %DISK%. Usual causes: fdrawcmd.sys not installed, no disk
echo in %DRV%, or the drive is a USB one - a USB floppy drive cannot do this whatever
echo software is used, because its own controller only ever speaks PC format.
goto :eof

:done
endlocal
