<#
    .SYNOPSIS
    Genera el ejecutable de AFIP/ARCA Sync con PyInstaller.

    .DESCRIPTION
    Este script corre en la PC del desarrollador para producir el build en
    dist/afip-arca-sync/. No lo necesita el usuario final: el resultado se
    empaqueta despues con Inno Setup (packaging/inno/afip-arca-sync.iss) en
    un unico setup.exe distribuible.

    Requiere: Python 3.11+ en el PATH.
#>

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "== Instalando dependencias (ui + build) ==" -ForegroundColor Cyan
python -m pip install -e ".[ui,build]"

Write-Host "== Corriendo PyInstaller ==" -ForegroundColor Cyan
python -m PyInstaller packaging/pyinstaller/afip_arca_sync.spec --clean --noconfirm

Write-Host "== Build listo en dist/afip-arca-sync ==" -ForegroundColor Green

$Iscc = Get-Command "iscc" -ErrorAction SilentlyContinue
if ($null -eq $Iscc) {
    Write-Host "Inno Setup Compiler (iscc) no esta en el PATH." -ForegroundColor Yellow
    Write-Host "Instala Inno Setup (https://jrsoftware.org/isinfo.php) para generar el setup.exe final," -ForegroundColor Yellow
    Write-Host "o compila packaging/inno/afip-arca-sync.iss manualmente desde su interfaz." -ForegroundColor Yellow
    exit 0
}

Write-Host "== Compilando instalador con Inno Setup ==" -ForegroundColor Cyan
& iscc "packaging\inno\afip-arca-sync.iss"

Write-Host "== Instalador listo en dist_installer\ ==" -ForegroundColor Green
