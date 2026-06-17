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

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

# Evita ejecutar demasiado pronto después del arranque del sistema.
# ARCA/Playwright puede fallar si la red, perfil de navegador o servicios aún no están estabilizados.
try {
    $LastBoot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
    $BootAgeMinutes = ((Get-Date) - $LastBoot).TotalMinutes

    if ($BootAgeMinutes -lt 5) {
        Start-Sleep -Seconds 180
    }
}
catch {
    Start-Sleep -Seconds 60
}

# Ventana horaria operativa antes de generar log.
$Now = Get-Date

if ($Now.Hour -lt $StartHour -or $Now.Hour -gt $EndHour) {
    exit 0
}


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
        [string[]]$Arguments,
        [int]$Retries = 0,
        [int]$RetryDelaySeconds = 60
    )

    $MaxAttempts = $Retries + 1
    $Attempt = 0

    while ($Attempt -lt $MaxAttempts) {
        $Attempt++

        Write-Log "Iniciando paso: $StepName | Intento $Attempt de $MaxAttempts"

        $TmpOut = Join-Path $env:TEMP "macondo_${StepName}_${PID}_${Attempt}_out.log"
        $TmpErr = Join-Path $env:TEMP "macondo_${StepName}_${PID}_${Attempt}_err.log"

        try {
            $Process = Start-Process `
                -FilePath $PythonPath `
                -ArgumentList $Arguments `
                -WorkingDirectory $ProjectPath `
                -NoNewWindow `
                -Wait `
                -PassThru `
                -RedirectStandardOutput $TmpOut `
                -RedirectStandardError $TmpErr

            if (Test-Path $TmpOut) {
                Get-Content $TmpOut | Out-File -FilePath $LogPath -Encoding UTF8 -Append
            }

            if (Test-Path $TmpErr) {
                Get-Content $TmpErr | Out-File -FilePath $LogPath -Encoding UTF8 -Append
            }

            $ExitCode = $Process.ExitCode
        }
        catch {
            $ExitCode = 1
            Write-Log "ERROR ejecutando proceso del paso ${StepName}: $($_.Exception.Message)"
        }
        finally {
            Remove-Item $TmpOut -ErrorAction SilentlyContinue
            Remove-Item $TmpErr -ErrorAction SilentlyContinue
        }

        if ($ExitCode -eq 0) {
            Write-Log "Paso finalizado correctamente: $StepName"
            return $true
        }

        Write-Log "ERROR en paso: $StepName | Codigo salida: $ExitCode"

        if ($Attempt -lt $MaxAttempts) {
            Write-Log "Reintentando paso $StepName en $RetryDelaySeconds segundos."
            Start-Sleep -Seconds $RetryDelaySeconds
        }
    }

    $AlertMessage = @"
Fecha/hora: $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))
Equipo: $env:COMPUTERNAME
Usuario: $env:USERNAME
Proyecto: macondo-afip-sync
Paso: $StepName
Intentos: $MaxAttempts
Log local: $LogPath
"@

    Send-GoogleChatAlert `
        -Title "ALERTA Macondo - Error sincronizacion AFIP/ARCA" `
        -Message $AlertMessage

    return $false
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

# 2. Sincronizacion padron_cuit desde CP
# Este paso consulta solo CUIT faltantes y actualiza cpe_lector al finalizar.
$PadronOk = Run-Step `
    -StepName "SYNC_PADRON_CUIT_FROM_CP" `
    -Arguments @(
        "-m", "src.sync_engine",
        "--sync-padron-cuit-from-cp"
    )

if (-not $PadronOk) {
    Write-Log "Se completo CPE, pero fallo la sincronizacion de padron_cuit."
    exit 1
}

# 3. Sincronizacion LPG Web
# Se ejecuta en modo visible porque ARCA/LPG no es estable en modo headless.
$LpgOk = Run-Step `
    -StepName "SYNC_LPG_WEB_AUTO" `
    -Arguments @(
        "-m", "src.sync_engine",
        "--sync-lpg-web-auto",
        "--dias-atras", "$DiasAtrasLpg",
        "--headless"
    ) `
    -Retries 2 `
    -RetryDelaySeconds 90

if (-not $LpgOk) {
    Write-Log "Se completo CPE, pero fallo LPG."
    exit 1
}
# 4. Sincronizacion padron_cuit desde LPG
$PadronLpgOk = Run-Step `
    -StepName "SYNC_PADRON_CUIT_FROM_LPG" `
    -Arguments @(
        "-m", "src.sync_engine",
        "--sync-padron-cuit-from-lpg"
    )

if (-not $PadronLpgOk) {
    Write-Log "Se completo LPG, pero fallo la sincronizacion de padron_cuit desde LPG."
    exit 1
}

# 5. Actualizacion LPG_LECTOR
$LpgLectorOk = Run-Step `
    -StepName "UPDATE_LPG_LECTOR" `
    -Arguments @(
        "-m", "src.sync_engine",
        "--update-lpg-lector"
    )

if (-not $LpgLectorOk) {
    Write-Log "Se completo LPG, pero fallo la actualizacion de LPG_LECTOR."
    exit 1
}

# 4. Actualizacion LPG_LECTOR
$LpgLectorOk = Run-Step `
    -StepName "UPDATE_LPG_LECTOR" `
    -Arguments @(
        "-m", "src.sync_engine",
        "--update-lpg-lector"
    )

if (-not $LpgLectorOk) {
    Write-Log "Se completo LPG, pero fallo la actualizacion de LPG_LECTOR."
    exit 1
}

Write-Log "Sincronizacion AFIP/ARCA finalizada correctamente."
exit 0