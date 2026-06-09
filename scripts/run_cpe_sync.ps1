# ============================================
# Macondo SRL - Sincronizacion AFIP/ARCA
# CPE + LPG
# ============================================

$ProjectPath = "C:\Users\franc\OneDrive\Escritorio\Web Service AFIP\macondo-afip-sync"
$PythonPath = Join-Path $ProjectPath ".venv\Scripts\python.exe"
$LogDir = Join-Path $ProjectPath "logs"

$Now = Get-Date
$Timestamp = $Now.ToString("yyyyMMdd_HHmmss")
$LogPath = Join-Path $LogDir "afip_sync_$Timestamp.log"

# Ventana horaria operativa
$StartHour = 8
$EndHour = 18

# Configuracion CPE
$TipoCpe = 74
$Sucursal = 0
$MargenReproceso = 20
$MaxRangoAuto = 1000

# Configuracion LPG
$DiasAtrasLpg = 10

function Write-Log {
    param (
        [string]$Message
    )

    $Line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') | $Message"
    $Line | Out-File -FilePath $LogPath -Encoding UTF8 -Append
    Write-Host $Line
}

function Send-GoogleChatAlert {
    param (
        [string]$Title,
        [string]$Message
    )

    $WebhookUrl = $env:MACONDO_CPE_CHAT_WEBHOOK

    if ([string]::IsNullOrWhiteSpace($WebhookUrl)) {
        Write-Log "Google Chat webhook no configurado. Se omite alerta."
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

        Write-Log "Alerta enviada a Google Chat."
    }
    catch {
        Write-Log "ERROR enviando alerta a Google Chat: $($_.Exception.Message)"
    }
}

function Run-Step {
    param (
        [string]$StepName,
        [string[]]$Arguments
    )

    Write-Log "Iniciando paso: $StepName"

    $PreviousErrorActionPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"

    & $PythonPath @Arguments >> $LogPath 2>&1

    $ExitCode = $LASTEXITCODE
    $ErrorActionPreference = $PreviousErrorActionPreference

    if ($ExitCode -ne 0) {
        Write-Log "ERROR en paso: $StepName | Codigo salida: $ExitCode"

        $AlertMessage = @"
Fecha/hora: $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))
Equipo: $env:COMPUTERNAME
Usuario: $env:USERNAME
Proyecto: macondo-afip-sync
Paso: $StepName
Codigo de salida: $ExitCode
Log local: $LogPath
"@

        Send-GoogleChatAlert `
            -Title "ALERTA Macondo - Error sincronizacion AFIP/ARCA" `
            -Message $AlertMessage

        return $false
    }

    Write-Log "Paso finalizado correctamente: $StepName"
    return $true
}

# ============================================
# Inicio
# ============================================

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

Write-Log "============================================"
Write-Log "Inicio sincronizacion AFIP/ARCA Macondo SRL"
Write-Log "Proyecto: $ProjectPath"
Write-Log "Python: $PythonPath"
Write-Log "Log: $LogPath"
Write-Log "Hora actual: $($Now.ToString('HH:mm:ss'))"
Write-Log "============================================"

if (-not (Test-Path $PythonPath)) {
    Write-Log "ERROR: No existe PythonPath: $PythonPath"
    Send-GoogleChatAlert `
        -Title "ALERTA Macondo - Python no encontrado" `
        -Message "No existe PythonPath: $PythonPath`nLog local: $LogPath"
    exit 1
}

if ($Now.Hour -lt $StartHour -or $Now.Hour -gt $EndHour) {
    Write-Log "Fuera de ventana horaria operativa ($StartHour:00 a $EndHour:59). Se omite ejecucion."
    exit 0
}

Set-Location $ProjectPath

# 1. Sincronizacion CPE
$CpeOk = Run-Step `
    -StepName "SYNC_CPE_AUTO" `
    -Arguments @(
        "-m", "src.sync_engine",
        "--sync-cpe-auto", "$TipoCpe", "$Sucursal",
        "--margen-reproceso", "$MargenReproceso",
        "--max-rango-auto", "$MaxRangoAuto"
    )

if (-not $CpeOk) {
    Write-Log "Se detiene el flujo porque fallo CPE."
    exit 1
}

# 2. Sincronizacion LPG Web
$LpgOk = Run-Step `
    -StepName "SYNC_LPG_WEB_AUTO" `
    -Arguments @(
        "-m", "src.sync_engine",
        "--sync-lpg-web-auto",
        "--dias-atras", "$DiasAtrasLpg",
        "--headless"
    )

if (-not $LpgOk) {
    Write-Log "Se completo CPE, pero fallo LPG."
    exit 1
}

Write-Log "Sincronizacion AFIP/ARCA finalizada correctamente."
exit 0