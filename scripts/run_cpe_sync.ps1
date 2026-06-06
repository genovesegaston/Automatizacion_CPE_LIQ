# ============================================================
# Macondo SRL - Sync automatico CPE AFIP/ARCA
# Ejecuta sync CPE solo entre 08:00 y 18:00
# ============================================================

$ErrorActionPreference = "Stop"

# Ruta del proyecto
$ProjectPath = "C:\Users\franc\OneDrive\Escritorio\Web Service AFIP\macondo-afip-sync"

# Ruta Python del entorno virtual
$PythonPath = Join-Path $ProjectPath ".venv\Scripts\python.exe"

# Carpeta de logs
$LogDir = Join-Path $ProjectPath "logs"

# Crear carpeta logs si no existe
if (!(Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir | Out-Null
}
function Send-GoogleChatAlert {
    param (
        [string]$Title,
        [string]$Message,
        [string]$LogPath
    )

    $WebhookUrl = $env:MACONDO_CPE_CHAT_WEBHOOK

    if ([string]::IsNullOrWhiteSpace($WebhookUrl)) {
        "Google Chat webhook no configurado. Se omite alerta." | Out-File -FilePath $LogPath -Encoding UTF8 -Append
        return
    }

    $Payload = @{
        text = "*$Title*`n$Message"
    } | ConvertTo-Json -Depth 5

    try {
        Invoke-RestMethod `
            -Uri $WebhookUrl `
            -Method Post `
            -ContentType "application/json; charset=UTF-8" `
            -Body $Payload | Out-Null

        "Alerta enviada a Google Chat." | Out-File -FilePath $LogPath -Encoding UTF8 -Append
    }
    catch {
        "ERROR enviando alerta a Google Chat: $($_.Exception.Message)" | Out-File -FilePath $LogPath -Encoding UTF8 -Append
    }
}
# Fecha/hora para archivo de log
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$LogPath = Join-Path $LogDir "cpe_sync_$Timestamp.log"

# Hora actual
$Now = Get-Date
$Hour = [int]$Now.Hour
$Minute = [int]$Now.Minute
$CurrentTimeText = $Now.ToString("HH:mm")

# Ventana operativa
$StartHour = 8
$EndHour = 18

# Registrar inicio
"============================================================" | Out-File -FilePath $LogPath -Encoding UTF8 -Append
"Inicio script: $($Now.ToString('yyyy-MM-dd HH:mm:ss'))" | Out-File -FilePath $LogPath -Encoding UTF8 -Append
"Hora detectada: $CurrentTimeText" | Out-File -FilePath $LogPath -Encoding UTF8 -Append

# Validar ventana horaria
if ($Hour -lt $StartHour -or $Hour -gt $EndHour) {
    "Fuera de ventana operativa. No se ejecuta sync." | Out-File -FilePath $LogPath -Encoding UTF8 -Append
    "Ventana permitida: 08:00 a 18:59" | Out-File -FilePath $LogPath -Encoding UTF8 -Append
    exit 0
}

# Validar Python
if (!(Test-Path $PythonPath)) {
    "ERROR: No se encontro Python del entorno virtual: $PythonPath" | Out-File -FilePath $LogPath -Encoding UTF8 -Append
    exit 1
}

# Ir al proyecto
Set-Location $ProjectPath

# Ejecutar sync CPE
"Ejecutando sync CPE..." | Out-File -FilePath $LogPath -Encoding UTF8 -Append

# Ejecutar sync CPE capturando stdout y stderr sin que PowerShell trate los logs como error fatal
$PreviousErrorActionPreference = $ErrorActionPreference
$ErrorActionPreference = "Continue"

& $PythonPath -m src.sync_engine --sync-cpe-auto 74 0 --margen-reproceso 20 --max-rango-auto 1000 >> $LogPath 2>&1

$ExitCode = $LASTEXITCODE
$ErrorActionPreference = $PreviousErrorActionPreference



"Codigo de salida: $ExitCode" | Out-File -FilePath $LogPath -Encoding UTF8 -Append
"Fin script: $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))" | Out-File -FilePath $LogPath -Encoding UTF8 -Append

if ($ExitCode -ne 0) {
    $AlertTitle = "ALERTA Macondo - Error en sincronizacion CPE"

    $AlertMessage = @"
Fecha/hora: $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))
Equipo: $env:COMPUTERNAME
Usuario: $env:USERNAME
Proyecto: macondo-afip-sync
Modulo: SYNC_CPE_AUTO
Codigo de salida: $ExitCode
Log local: $LogPath
"@

    Send-GoogleChatAlert `
        -Title $AlertTitle `
        -Message $AlertMessage `
        -LogPath $LogPath
}

exit $ExitCode