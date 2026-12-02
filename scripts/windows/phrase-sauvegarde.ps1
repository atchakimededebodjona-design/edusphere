# Phrase secrète des sauvegardes, côté ordinateur de l'exploitant (2026-12-02).
#
#   -Proposer : propose une phrase au hasard, facile à noter, et la met dans le presse-papiers.
#   -Verifier : prend la dernière copie des réglages sur Backblaze et la rouvre avec la phrase TAPÉE d'après le
#               papier. Prouve que la phrase notée suffit, sans le serveur. Le contenu déchiffré n'est jamais
#               écrit ni affiché.
#
# Voir docs/deployment/BACKUPS_PRODUCTION.md. Outils : rclone (remote déjà configuré) et gpg (livré avec Git).
param(
    [switch]$Proposer,
    [switch]$Verifier,
    [System.Security.SecureString]$Phrase,
    [string]$Remote = "backblaze-edulinkage:edulinkage-backups",
    [string]$Gpg = "C:\Program Files\Git\usr\bin\gpg.exe"
)
$ErrorActionPreference = "Stop"

function New-Phrase {
    # 12 syllabes tirées au sort (16 consonnes x 5 voyelles) : environ 76 bits, sans accent ni lettre ambiguë.
    $consonnes = "bcdfgjklmnprstvz"; $voyelles = "aeiou"
    $rng = New-Object System.Security.Cryptography.RNGCryptoServiceProvider
    $octet = New-Object byte[] 1
    function Get-Tirage([int]$max) {
        # Rejet des valeurs au-delà du dernier multiple : chaque syllabe a exactement la même chance.
        do { $rng.GetBytes($octet) } while ($octet[0] -ge (256 - (256 % $max)))
        return $octet[0] % $max
    }
    $groupes = foreach ($g in 1..6) {
        -join (1..2 | ForEach-Object { $consonnes[(Get-Tirage 16)]; $voyelles[(Get-Tirage 5)] })
    }
    return ($groupes -join "-")
}

# gpg livré avec Git attend des chemins « /c/Users/... ».
function ConvertTo-CheminGit([string]$Chemin) {
    return "/" + $Chemin.Substring(0, 1).ToLower() + $Chemin.Substring(2).Replace('\', '/')
}

# Rend "ok", "mauvaise" (phrase refusée) ou le message technique de gpg : une panne de l'outil ne doit jamais
# être annoncée comme une mauvaise phrase.
function Test-Phrase([string]$Fichier, [System.Security.SecureString]$Secret) {
    # Passée par l'entrée standard : jamais en argument (visible dans la liste des programmes) ni dans un fichier.
    $dossier = Join-Path $env:TEMP ("edl-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
    New-Item -ItemType Directory $dossier | Out-Null
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secret)
    $encodage = [Console]::InputEncoding
    try {
        # Sinon Windows envoie une marque invisible (BOM) avant la phrase, qui serait alors refusée.
        [Console]::InputEncoding = [Text.Encoding]::ASCII
        $info = New-Object System.Diagnostics.ProcessStartInfo
        $info.FileName = $Gpg
        $info.Arguments = "--homedir `"$(ConvertTo-CheminGit $dossier)`" --batch --yes --quiet --no-tty --pinentry-mode loopback " +
            "--passphrase-fd 0 --output /dev/null --decrypt `"$(ConvertTo-CheminGit $Fichier)`""
        $info.UseShellExecute = $false; $info.CreateNoWindow = $true
        $info.RedirectStandardInput = $true; $info.RedirectStandardError = $true
        $processus = [System.Diagnostics.Process]::Start($info)
        $octets = [Text.Encoding]::ASCII.GetBytes([Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr).Trim() + "`n")
        $processus.StandardInput.BaseStream.Write($octets, 0, $octets.Length)
        $processus.StandardInput.Close()
        $message = $processus.StandardError.ReadToEnd()
        $processus.WaitForExit()
        if ($processus.ExitCode -eq 0) { return "ok" }
        if ($message -match "decryption failed") { return "mauvaise" }
        return $message.Trim()
    }
    finally {
        [Console]::InputEncoding = $encodage
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        $agent = Join-Path (Split-Path $Gpg) "gpgconf.exe"
        if (Test-Path $agent) {
            $ErrorActionPreference = "Continue"
            & $agent --homedir (ConvertTo-CheminGit $dossier) --kill gpg-agent 2>$null | Out-Null
        }
        Remove-Item -Recurse -Force $dossier -ErrorAction SilentlyContinue
    }
}

if ($Proposer) {
    $nouvelle = New-Phrase
    Set-Clipboard -Value $nouvelle
    Write-Host ""
    Write-Host "  Phrase secrète proposée :" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "      $nouvelle" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "  1. Notez-la sur papier, à DEUX endroits sûrs. Les tirets comptent."
    Write-Host "  2. Elle est déjà copiée : collez-la dans la console du serveur quand il la demande."
    Write-Host "  3. Ne l'envoyez à personne, pas même à Claude, et n'en faites pas de capture d'écran."
    Write-Host ""
    Read-Host "  Quand elle est notée ET collée sur le serveur, appuyez sur Entrée (le presse-papiers sera vidé)"
    Set-Clipboard -Value " "
    Clear-Host
    Write-Host "  Phrase effacée de l'écran et du presse-papiers."
    exit 0
}

if ($Verifier) {
    if (-not (Test-Path $Gpg)) { Write-Host "  gpg introuvable : $Gpg" -ForegroundColor Red; exit 1 }
    Write-Host ""
    Write-Host "  Recherche de la dernière copie chiffrée sur Backblaze..."
    $nom = & rclone lsf $Remote --files-only --max-depth 1 --include "reglages_*.tar.gz.gpg" | Sort-Object | Select-Object -Last 1
    if (-not $nom) { Write-Host "  Aucune copie chiffrée trouvée sur Backblaze." -ForegroundColor Red; exit 1 }
    $temp = Join-Path $env:TEMP ("edl-copie-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
    New-Item -ItemType Directory $temp | Out-Null
    try {
        & rclone copyto "$Remote/$nom" (Join-Path $temp $nom)
        if ($LASTEXITCODE -ne 0) { Write-Host "  Téléchargement impossible." -ForegroundColor Red; exit 1 }
        Write-Host "  Copie : $nom"
        Write-Host ""
        if (-not $Phrase) { $Phrase = Read-Host "  TAPEZ la phrase en la lisant sur votre papier (rien de lisible ne s'affiche)" -AsSecureString }
        Write-Host ""
        $resultat = Test-Phrase (Join-Path $temp $nom) $Phrase
        if ($resultat -eq "ok") {
            Write-Host "  C'EST LA BONNE PHRASE. Cette phrase et votre compte Backblaze suffisent pour rouvrir les copies." -ForegroundColor Green
            exit 0
        }
        if ($resultat -ne "mauvaise") {
            Write-Host "  Problème technique, sans rapport avec votre phrase :" -ForegroundColor Red
            Write-Host "  $resultat"
            exit 1
        }
        Write-Host "  CETTE PHRASE N'OUVRE PAS LA COPIE. Vérifiez votre papier (tirets, lettres) et recommencez." -ForegroundColor Red
        exit 2
    }
    finally { Remove-Item -Recurse -Force $temp -ErrorAction SilentlyContinue }
}

Write-Host "Usage : phrase-sauvegarde.ps1 -Proposer | -Verifier"
exit 1
