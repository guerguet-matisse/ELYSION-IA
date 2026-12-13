# Installe le raccourci ELYSION sur le bureau.
#   Poste employé : double-cliquez sur Installer.cmd (adresse du serveur demandée).
#   Poste serveur : placez ce dossier « desktop » dans le dossier ELYSION (à côté de docker-compose.yml).
param([string]$Url)
$ErrorActionPreference = 'Stop'
$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$projet = Split-Path -Parent $src
$serveur = Test-Path (Join-Path $projet 'docker-compose.yml')

if ($serveur) { $dest = $projet } else { $dest = Join-Path $env:LOCALAPPDATA 'ELYSION' }
New-Item -ItemType Directory -Force -Path $dest | Out-Null
Copy-Item (Join-Path $src 'ELYSION.exe') $dest -Force
Copy-Item (Join-Path $src 'elysion.ico') $dest -Force

$ini = Join-Path $dest 'ELYSION.ini'
if (-not $Url -and -not (Test-Path $ini)) {
    if ($serveur) { $Url = 'https://localhost' }
    else { $Url = Read-Host "Adresse du serveur ELYSION (ex. https://elysion.monentreprise.local)" }
}
if ($Url) {
    if ($Url -notmatch '^https?://[^\s/]+') { throw "Adresse invalide : $Url" }
    $auto = if ($serveur) { 'true' } else { 'false' }
    @("; Adresse du serveur ELYSION", "url=$($Url.TrimEnd('/'))", "; Proposer de démarrer le serveur Docker s'il ne répond pas", "autostart=$auto") |
        Set-Content -Path $ini -Encoding UTF8
}

$bureau = [Environment]::GetFolderPath('Desktop')
$wsh = New-Object -ComObject WScript.Shell
$lnk = $wsh.CreateShortcut((Join-Path $bureau 'ELYSION.lnk'))
$lnk.TargetPath = Join-Path $dest 'ELYSION.exe'
$lnk.WorkingDirectory = $dest
$lnk.IconLocation = (Join-Path $dest 'elysion.ico') + ',0'
$lnk.Description = "ELYSION - IA privée d'entreprise"
$lnk.Save()
Write-Host "ELYSION est installé : raccourci créé sur le bureau ($(if ($serveur) {'poste serveur'} else {'poste employé'}))." -ForegroundColor Green
