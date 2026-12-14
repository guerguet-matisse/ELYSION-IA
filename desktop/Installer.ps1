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
# Mise à jour : arrête l'ancien agent / l'ancienne fenêtre ELYSION (sinon le fichier est verrouillé et l'ancienne version reste active)
$cible = Join-Path $dest 'ELYSION.exe'
Get-CimInstance Win32_Process -Filter "Name='ELYSION.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.ExecutablePath -and ($_.ExecutablePath -ieq $cible) } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 800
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
# Agent ELYSION : recherche dans les fichiers personnels de l'utilisateur (Documents, Bureau, Téléchargements)
$exe = Join-Path $dest 'ELYSION.exe'
$demarrage = [Environment]::GetFolderPath('Startup')          # démarre à chaque ouverture de session, sans fenêtre
$a = $wsh.CreateShortcut((Join-Path $demarrage 'Agent ELYSION.lnk'))
$a.TargetPath = $exe; $a.Arguments = '--agent'; $a.WorkingDirectory = $dest
$a.IconLocation = (Join-Path $dest 'elysion.ico') + ',0'; $a.Description = 'Agent ELYSION (fichiers personnels)'
$a.Save()
$menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'ELYSION'
New-Item -ItemType Directory -Force -Path $menu | Out-Null
$r = $wsh.CreateShortcut((Join-Path $menu 'Agent ELYSION - réglages.lnk'))
$r.TargetPath = $exe; $r.Arguments = '--agent-settings'; $r.WorkingDirectory = $dest
$r.IconLocation = (Join-Path $dest 'elysion.ico') + ',0'; $r.Description = 'Associer ce PC et choisir les dossiers lus'
$r.Save()
Start-Process -FilePath $exe -ArgumentList '--agent' -WindowStyle Hidden
Write-Host "Agent ELYSION démarré. Pour associer ce PC : menu Démarrer > ELYSION > Agent ELYSION - réglages." -ForegroundColor Cyan
Write-Host "ELYSION est installé : raccourci créé sur le bureau ($(if ($serveur) {'poste serveur'} else {'poste employé'}))." -ForegroundColor Green
