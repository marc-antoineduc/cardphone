# Envoie le code de CardPhone sur le Cardputer Zero.
#
# Utilisation : double-clique sur deploy.cmd, ou dans PowerShell :  .\deploy.ps1
#
# Ton Cardputer : écris son adresse dans deploy.hosts.txt (à côté de ce script), une par ligne,
# sous la forme utilisateur@adresse. Ce fichier reste sur ton PC (il n'est pas dans le dépôt git).
#   pi@cardputer.local
#   pi@192.168.1.50
# On essaie les lignes dans l'ordre : le nom en .local suit le Zero même si son adresse change,
# mais Windows ne le trouve pas toujours, d'où les adresses en plus.
#
# Première fois : sur le Zero, lance  bash ~/cardphone/install.sh
# Ensuite, après chaque envoi :       systemctl --user restart cardphone

$Liste = Join-Path $PSScriptRoot "deploy.hosts.txt"
if (Test-Path $Liste) {
    $Hotes = @(Get-Content $Liste | ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not $_.StartsWith("#") })
} else {
    $Hotes = @("pi@cardputer.local")
    Write-Host "Pas de deploy.hosts.txt : on essaie $($Hotes[0])."
}
$Dossier = "~/cardphone"

$Cible = $null
foreach ($Hote in $Hotes) {
    # Le Zero répond avec son adresse IP : on s'en sert pour la suite, car le nom
    # en .local peut marcher une fois et plus la suivante.
    $Utilisateur = $Hote.Split("@")[0]
    $Ip = ssh -o BatchMode=yes -o ConnectTimeout=4 $Hote "hostname -I | cut -d' ' -f1" 2>$null
    if ($LASTEXITCODE -eq 0 -and $Ip) { $Cible = "$Utilisateur@$($Ip.Trim())"; break }
}
if (-not $Cible) {
    Write-Host "Cardputer introuvable ($($Hotes -join ', ')) : est-il allumé et sur le Wi-Fi ?"
    exit 1
}

$Fichiers = Get-ChildItem -Path $PSScriptRoot -File |
    Where-Object { $_.Extension -in @(".py", ".sh") -or $_.Name -in @("README.md", "LICENSE", "app-builder.json", "regions.json") } |
    ForEach-Object { $_.FullName }

Write-Host "Envoi de $($Fichiers.Count) fichiers vers ${Cible}:$Dossier ..."
ssh $Cible "mkdir -p $Dossier/packaging $Dossier/screenshots"
scp $Fichiers "${Cible}:$Dossier/"
# Le scp de Windows ne comprend pas « * » : on liste les fichiers nous-mêmes.
$Packaging = Get-ChildItem -Path (Join-Path $PSScriptRoot "packaging") -File -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }
$Captures  = Get-ChildItem -Path (Join-Path $PSScriptRoot "screenshots") -Filter *.png -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }
if ($Packaging) { scp $Packaging "${Cible}:$Dossier/packaging/" }
if ($Captures)  { scp $Captures "${Cible}:$Dossier/screenshots/" }
ssh $Cible "chmod +x $Dossier/*.sh; systemctl --user is-active --quiet cardphone && systemctl --user restart cardphone && echo 'Service CardPhone relancé.'"
