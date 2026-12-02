# Essai de Patrimoine.exe en CI Windows (D-126) : lancement normal, comme un double-clic.
# La fenêtre doit s'ouvrir avec WebView2 (processus msedgewebview2 lancé par Patrimoine.exe),
# sans repli sur le navigateur. Dossier de données vide et propre à chaque essai.
param([Parameter(Mandatory)] [string] $Nom)
$ErrorActionPreference = 'Stop'
$data = Join-Path $env:RUNNER_TEMP "donnees-$Nom"
New-Item -ItemType Directory -Force $data | Out-Null
$env:PATRIMOINE_DATA_DIR = $data
$env:PYTHONUNBUFFERED = '1' # messages de l'app visibles ici même si elle est arrêtée net
$exe = Resolve-Path 'dist\Patrimoine\Patrimoine.exe'
# -NoNewWindow : lancement direct (CreateProcess), sans l'avertissement « Fichier ouvert » que
# Windows montre pour un exe venu d'Internet et qui attendrait un clic indéfiniment en CI.
# L'utilisateur, lui, voit cet avertissement (ou SmartScreen) et choisit d'exécuter.
$proc = Start-Process -FilePath $exe -NoNewWindow -PassThru
try {
  $seen = $false
  for ($i = 0; $i -lt 90 -and -not $seen; $i++) {
    if ($proc.HasExited) { throw "Patrimoine.exe s'est arrêté (code $($proc.ExitCode))" }
    $children = Get-CimInstance Win32_Process -Filter "Name = 'msedgewebview2.exe'" |
      Where-Object { $_.ParentProcessId -eq $proc.Id }
    if ($children) { $seen = $true } else { Start-Sleep -Milliseconds 500 }
  }
  if (-not $seen) { throw "Aucun moteur WebView2 lancé par Patrimoine.exe en 45 s ($Nom)" }
  # Jeton de lancement (D-167) : la page de la fenêtre est passée par /entree et parle à l'API
  # avec le cookie reçu (« page » vrai dans /api/window, demandé avec le secret du fichier).
  $portFile = Join-Path $data 'lancement.lock.port'
  $entered = $false
  for ($i = 0; $i -lt 60 -and -not $entered; $i++) {
    if (Test-Path $portFile) {
      $info = Get-Content $portFile -Raw | ConvertFrom-Json
      try {
        $state = Invoke-RestMethod "http://127.0.0.1:$($info.port)/api/window" -TimeoutSec 2 -Headers @{ 'X-Patrimoine-Acces' = $info.secret }
        $entered = $state.page -eq $true
      } catch {}
    }
    if (-not $entered) { Start-Sleep -Milliseconds 500 }
  }
  if (-not $entered) { throw "La page de la fenêtre n'a pas reçu l'accès en 30 s ($Nom)" }
  Write-Output "OK ($Nom) : fenêtre ouverte avec WebView2, page entrée par le jeton de lancement"
} finally {
  Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
  Start-Sleep -Seconds 2 # le verrou et le moteur web se libèrent avant l'essai suivant
}
