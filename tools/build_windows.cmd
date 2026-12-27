@echo off
setlocal
set "MM_REBUILD="
if "%~2"=="--rebuild" set "MM_REBUILD=/A"
rem Build with MSVC x64 and upstream PDCurses 3.9, WIDE=Y UTF8=Y.
set "MM_PDC=%~dp0..\build\windows\PDCurses-3.9"
if not "%~1"=="" set "MM_PDC=%~1"
if not exist "%MM_PDC%\wincon\Makefile.vc" (
  echo Extract upstream PDCurses 3.9 under build\windows first, or pass its path.
  exit /b 1
)
if not defined VCINSTALLDIR (
  for %%E in (BuildTools Community Professional Enterprise) do if exist "%ProgramFiles%\Microsoft Visual Studio\2022\%%E\VC\Auxiliary\Build\vcvars64.bat" set "MM_VS=%ProgramFiles%\Microsoft Visual Studio\2022\%%E"
)
if not defined VCINSTALLDIR call "%MM_VS%\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 exit /b 1
pushd "%MM_PDC%\wincon"
nmake -nologo -f Makefile.vc WIDE=Y UTF8=Y pdcurses.lib
if errorlevel 1 (popd & exit /b 1)
popd
pushd "%~dp0.."
nmake -nologo %MM_REBUILD% -f Makefile.msv CURS_DIR="%MM_PDC%"
if errorlevel 1 (popd & exit /b 1)
cl -nologo -EHsc -utf-8 tests\test_textcodec.cc mmail\textcodec.cc -Fe:build\windows\textcodec-test.exe -Fo:build\windows\
if errorlevel 1 (popd & exit /b 1)
build\windows\textcodec-test.exe
if errorlevel 1 (popd & exit /b 1)
cl -nologo -EHsc -utf-8 tests\winconsole_smoke.cc -Fe:build\windows\winconsole-smoke.exe -Fo:build\windows\ user32.lib psapi.lib
if errorlevel 1 (popd & exit /b 1)
popd
endlocal
