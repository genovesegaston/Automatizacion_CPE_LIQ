# Wrapper delgado para Windows Task Scheduler.
#
# Toda la logica de pasos, reintentos, ventana horaria y alertas vive ahora
# en Python (afip_arca_sync.orchestration.runner), invocada a traves del CLI
# unificado. Este script solo resuelve rutas y llama al interprete correcto.
#
# Uso en el Programador de tareas de Windows:
#   Programa/script:  powershell.exe
#   Argumentos:        -ExecutionPolicy Bypass -File "C:\ruta\al\repo\scripts\run_sync.ps1" -Profile "mi-empresa"
#
# Se recomienda configurar en el Programador de tareas un retraso de inicio
# de unos minutos tras el arranque del sistema, para evitar ejecutar la
# sincronizacion antes de que la red/Playwright esten estables.

param(
    [Parameter(Mandatory = $true)]
    [string]$Profile,

    [switch]$Headless
)

$ProjectPath = Split-Path -Parent $PSScriptRoot
$PythonPath = Join-Path $ProjectPath ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonPath)) {
    $PythonPath = "python"
}

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$Arguments = @("-m", "afip_arca_sync.cli", "run-all", "--profile", $Profile)

if ($Headless) {
    $Arguments += "--headless"
} else {
    $Arguments += "--no-headless"
}

Set-Location $ProjectPath

& $PythonPath @Arguments
exit $LASTEXITCODE
