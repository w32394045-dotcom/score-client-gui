@echo off
setlocal
cd /d "%~dp0"

rem 按顺序找一个能用的 Python 3.6+ 解释器
set "PYEXE="
where python >nul 2>nul
if errorlevel 1 goto try_py
python --version >nul 2>&1
if errorlevel 1 goto try_py
set "PYEXE=python"
goto have_py

:try_py
where py >nul 2>nul
if errorlevel 1 goto try_bundled
py -3 --version >nul 2>&1
if errorlevel 1 goto try_bundled
set "PYEXE=py"
goto have_py

:try_bundled
if exist "C:\Users\ptfm\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" set "PYEXE=C:\Users\ptfm\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if not defined PYEXE goto nopython
goto have_py

:have_py
echo 使用解释器：%PYEXE%
"%PYEXE%" "%~dp0score_client_gui.py"
if errorlevel 1 pause
goto end

:nopython
echo [错误] 没有找到可用的 Python 3.6+
echo 请先安装 Python（安装时勾选 Add Python to PATH），再双击本文件。
pause

:end
endlocal