@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1

if not exist "avance_receptor\prototipo.py" (
    echo Coloca este archivo en Paquete_OE4_Tesis, junto a la carpeta avance_receptor.
    goto :error
)
if not exist "avance_receptor\panel_estado_corregido.html" (
    echo Coloca panel_estado_corregido.html dentro de avance_receptor.
    goto :error
)

set "TESIS_RECEPTOR_PYTHON=%CD%\.venv\Scripts\python.exe"
if not exist "%TESIS_RECEPTOR_PYTHON%" (
    py -3.12 -c "import struct, sys; sys.exit(0 if struct.calcsize('P') == 8 else 1)" >nul 2>&1
    if errorlevel 1 (
        echo Instala Python 3.12 de 64 bits con el lanzador py y vuelve a abrir este archivo.
        goto :error
    )
    echo Creando el entorno de Python para esta computadora...
    py -3.12 -m venv .venv || goto :error
)

"%TESIS_RECEPTOR_PYTHON%" -c "import numpy, scipy, sklearn" >nul 2>&1
if errorlevel 1 (
    echo Instalando las dependencias del receptor...
    "%TESIS_RECEPTOR_PYTHON%" -m pip install -r ".\avance_receptor\requirements_prototipo.txt" || goto :error
)

powershell.exe -NoLogo -NoProfile -Command ^
    "$clave = Read-Host 'Token privado de prueba' -AsSecureString;" ^
    "if ($clave.Length -eq 0) { Write-Error 'El token no puede estar vacio.'; exit 1 };" ^
    "$tokenTesis = [System.Net.NetworkCredential]::new('', $clave).Password;" ^
    "$registroTesis = '.\resultados\avisos_' + (Get-Date -Format yyyyMMdd_HHmmss) + '.jsonl';" ^
    "& $env:TESIS_RECEPTOR_PYTHON '.\avance_receptor\prototipo.py' serve --host 0.0.0.0 --port 8000 --panel '.\avance_receptor\panel_estado_corregido.html' --registro $registroTesis --token $tokenTesis;" ^
    "exit $LASTEXITCODE"
if errorlevel 1 goto :error

popd
exit /b 0

:error
popd
pause
exit /b 1
