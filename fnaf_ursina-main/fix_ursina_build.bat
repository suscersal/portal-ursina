@echo off
chcp 65001 >nul
setlocal

REM Путь к системному Python (проверьте, если у вас другой)
set SYS_PY=C:\Users\ArStream\AppData\Local\Programs\Python\Python313
set BUILD_PY=build_Windows\python

echo === 1. Копируем numpy ===
xcopy "%SYS_PY%\Lib\site-packages\numpy" "%BUILD_PY%\Lib\site-packages\numpy" /E /I /Y /Q >nul
xcopy "%SYS_PY%\Lib\site-packages\numpy.libs" "%BUILD_PY%\Lib\site-packages\numpy.libs" /E /I /Y /Q >nul
xcopy "%SYS_PY%\Lib\site-packages\numpy-2.2.2.dist-info" "%BUILD_PY%\Lib\site-packages\numpy-2.2.2.dist-info" /E /I /Y /Q >nul

echo === 2. Копируем стандартную библиотеку (кроме site-packages) ===
robocopy "%SYS_PY%\Lib" "%BUILD_PY%\Lib" /E /XD "%SYS_PY%\Lib\site-packages" /XD "__pycache__" /NFL /NDL /NJH /NJS /NC /NS /NP >nul
if %errorlevel% GEQ 8 (
    echo ВНИМАНИЕ: robocopy завершился с ошибкой %errorlevel%
) else (
    echo robocopy выполнен успешно
)

echo === 3. Копируем метаданные panda3d-gltf ===
xcopy "%SYS_PY%\Lib\site-packages\panda3d_gltf-1.3.0.dist-info" "%BUILD_PY%\Lib\site-packages\panda3d_gltf-1.3.0.dist-info" /E /I /Y /Q >nul

echo === 4. Копируем avcodec-55.dll ===
copy "%SYS_PY%\Lib\site-packages\panda3d\avcodec-55.dll" "%BUILD_PY%\Lib\site-packages\panda3d\avcodec-55.dll" /Y >nul

echo.
echo Готово! Теперь можно запускать:
echo   build_Windows\python\python.exe main.py