@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "VENV_PY=.venv\Scripts\python.exe"
set "PORTABLE_PY=runtime\python\python.exe"
if exist runtime\ goto portable
if exist "%VENV_PY%" goto packages

py -3.12 -m venv .venv >nul 2>&1
if not errorlevel 1 goto packages
python -c "import sys; assert (3, 11) <= sys.version_info[:2] <= (3, 13)" >nul 2>&1
if errorlevel 1 (
    echo Install Python 3.12 for Windows and add it to PATH. See README.md.
    goto failed
)
python -m venv .venv || goto failed

:packages
"%VENV_PY%" -c "import av, numpy, PIL" >nul 2>&1
if errorlevel 1 (
    echo Installing Haishiba Editing Room dependencies...
    "%VENV_PY%" -m pip install --only-binary=:all: -r requirements.txt || goto failed
)

"%VENV_PY%" start_editor.py %*
if errorlevel 1 goto failed
goto done

:portable
set "FFMPEG_PATH=%CD%\runtime\ffmpeg\bin\ffmpeg.exe"
if not exist "%PORTABLE_PY%" goto incomplete
if not exist "%FFMPEG_PATH%" goto incomplete
"%PORTABLE_PY%" -X utf8 -B start_editor.py %*
if errorlevel 1 goto failed

:done
popd
exit /b 0

:incomplete
echo The portable runtime is incomplete. Extract the complete ZIP and try again.
goto failed

:failed
echo Could not start Haishiba Editing Room. See README.md for setup instructions.
pause
popd
exit /b 1
