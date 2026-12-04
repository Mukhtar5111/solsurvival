param(
    [Parameter(Mandatory = $true)]
    [string]$HfUsername,
    [string]$SpaceName = "solsurvival"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

# Prompt securely without echoing token to terminal or saving it to disk
$SecureToken = Read-Host "Paste your Hugging Face WRITE token (from https://huggingface.co/settings/tokens)" -AsSecureString
$Bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureToken)
try {
    $PlainToken = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($Bstr)
} finally {
    [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Bstr)
}

if ([string]::IsNullOrWhiteSpace($PlainToken)) {
    throw "Hugging Face token cannot be empty."
}

$TempDir = Join-Path $env:TEMP ("hf-deploy-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $TempDir | Out-Null

try {
    # Copy only runtime files (avoids HF Git-LFS rejection on docs/screenshots/*.png)
    Copy-Item (Join-Path $RepoRoot "Dockerfile") $TempDir
    Copy-Item (Join-Path $RepoRoot "README.md") $TempDir
    Copy-Item (Join-Path $RepoRoot "requirements.txt") $TempDir
    Copy-Item (Join-Path $RepoRoot "main.py") $TempDir
    Copy-Item (Join-Path $RepoRoot ".env.example") $TempDir
    Copy-Item (Join-Path $RepoRoot "src") $TempDir -Recurse

    Push-Location $TempDir
    git init -b main | Out-Null
    git add -A
    git commit -m "Deploy SolSurvival Docker Space" | Out-Null
    $RemoteUrl = "https://$($HfUsername):$($PlainToken)@huggingface.co/spaces/$($HfUsername)/$($SpaceName)"
    git push --force $RemoteUrl main
    Pop-Location

    Write-Host ""
    Write-Host "Deployed cleanly!" -ForegroundColor Green
    Write-Host "Space page: https://huggingface.co/spaces/$HfUsername/$SpaceName"
    Write-Host "Direct live app URL (wait ~90s for Docker build): https://$($HfUsername.ToLower())-$($SpaceName.ToLower()).hf.space"
} finally {
    if (Test-Path $TempDir) {
        Remove-Item $TempDir -Recurse -Force
    }
}
