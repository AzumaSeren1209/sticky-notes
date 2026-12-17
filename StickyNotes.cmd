@echo off
setlocal
cd /d "%~dp0"
set "PATH=%CD%\runtime\bin;%PATH%"
set "XDG_DATA_DIRS=%CD%\runtime\share"
set "GI_TYPELIB_PATH=%CD%\runtime\lib\girepository-1.0"
set "GSETTINGS_SCHEMA_DIR=%CD%\runtime\share\glib-2.0\schemas"
start "" "%CD%\runtime\bin\pythonw.exe" -E -s "%CD%\run.py" %*
