<#
.SYNOPSIS
  Builds PumpDash as an MSIX package for the Microsoft Store.

.DESCRIPTION
  Tauri builds installers (NSIS), not MSIX, so this packs the app itself:
    1. the backend sidecar (PyInstaller) and the Tauri app exe, unless -SkipBuild
    2. a package folder: PumpDash.exe, pumpdash-backend.exe, Assets\, AppxManifest.xml
    3. resources.pri (makepri), so the scaled and unplated icons resolve
    4. PumpDash_<version>_x64.msix (makeappx)

  The Store signs the package after certification: upload the .msix as built.
  -TestSign also signs it with a self-signed certificate for installing on
  this PC before submitting (see the end of this script's output).

  Needs the Windows SDK (makeappx, makepri, signtool):
    winget install Microsoft.WindowsSDK.10.0.26100

.PARAMETER SkipBuild
  Package the app exe and sidecar already built in src-tauri\target\release.

.PARAMETER TestSign
  Sign with a self-signed certificate whose subject is identity.json's
  publisher, for a local test install. Never upload a test-signed package.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File build-msix.ps1
  powershell -ExecutionPolicy Bypass -File build-msix.ps1 -SkipBuild -TestSign
#>
[CmdletBinding()]
param(
  [switch]$SkipBuild,
  [switch]$TestSign
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Root = $PSScriptRoot
$Dash = Join-Path $Root 'dashboard'
$Msix = Join-Path $Dash 'msix'
$Out = Join-Path $Msix 'out'
$Layout = Join-Path $Out 'layout'
$Release = Join-Path $Dash 'src-tauri\target\release'
$Triple = 'x86_64-pc-windows-msvc'
$Sidecar = Join-Path $Dash "src-tauri\binaries\pumpdash-backend-$Triple.exe"

function Step($text) { Write-Host ''; Write-Host "=== $text ===" -ForegroundColor Cyan }
function Fail($text) { Write-Host "ERROR: $text" -ForegroundColor Red; exit 1 }

function Find-SdkTool($name) {
  $kits = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
  $found = Get-ChildItem -Path $kits -Filter $name -Recurse -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -match '\\x64\\' } |
    Sort-Object { $_.Directory.Parent.Name } -Descending |
    Select-Object -First 1
  if (-not $found) {
    Fail "$name not found. Install the Windows SDK: winget install Microsoft.WindowsSDK.10.0.26100"
  }
  return $found.FullName
}

# --- version and identity ---------------------------------------------------

$pkg = Get-Content (Join-Path $Dash 'package.json') -Raw | ConvertFrom-Json
if ($pkg.version -notmatch '^(\d+)\.(\d+)\.(\d+)$') { Fail "package.json version '$($pkg.version)' is not x.y.z" }
# the store wants four parts with the last one 0
$Version = "$($pkg.version).0"

$identity = Get-Content (Join-Path $Msix 'identity.json') -Raw | ConvertFrom-Json
$placeholder = $identity.identityName -like '00000Placeholder*' -or $identity.publisher -like 'CN=00000000-*'
if ($placeholder -and -not $TestSign) {
  Fail "dashboard\msix\identity.json still has placeholder values. Copy Package/Identity/Name, Package/Identity/Publisher and Package/Properties/PublisherDisplayName from Partner Center > Product management > Product identity."
}

$makeappx = Find-SdkTool 'makeappx.exe'
$makepri = Find-SdkTool 'makepri.exe'

# --- 1. build ---------------------------------------------------------------

if (-not $SkipBuild) {
  Step 'Building the app exe (frontend and Tauri shell)'
  # the python backend sidecar is built separately (README: Building From
  # Source); this only packages it
  if (-not (Test-Path $Sidecar)) { Fail "sidecar missing at $Sidecar. Build the Python backend first (README: Building From Source)." }
  Push-Location $Dash
  try {
    & npm ci
    if ($LASTEXITCODE -ne 0) { Fail 'npm ci failed' }
    & node_modules\.bin\tauri.cmd build --no-bundle
    if ($LASTEXITCODE -ne 0) { Fail 'tauri build failed' }
  } finally {
    Pop-Location
  }
}

$appExe = Join-Path $Release 'app.exe'
if (-not (Test-Path $appExe)) { Fail "app exe missing at $appExe. Build it first: npx tauri build --no-bundle" }
# tauri copies the sidecar next to the exe without its target triple; fall back to the binaries folder
$backendExe = Join-Path $Release 'pumpdash-backend.exe'
if (-not (Test-Path $backendExe)) { $backendExe = $Sidecar }
if (-not (Test-Path $backendExe)) { Fail 'backend sidecar missing. Build the Python backend first (README: Building From Source).' }

# --- 2. package folder ------------------------------------------------------

Step "Laying out PumpDash $Version"
if (Test-Path $Out) { Remove-Item $Out -Recurse -Force }
New-Item -ItemType Directory -Path $Layout | Out-Null
Copy-Item $appExe (Join-Path $Layout 'PumpDash.exe')
Copy-Item $backendExe (Join-Path $Layout 'pumpdash-backend.exe')
Copy-Item (Join-Path $Msix 'Assets') (Join-Path $Layout 'Assets') -Recurse

$manifest = Get-Content (Join-Path $Msix 'AppxManifest.xml') -Raw
$manifest = $manifest.Replace('{{IDENTITY_NAME}}', $identity.identityName)
$manifest = $manifest.Replace('{{PUBLISHER}}', [System.Security.SecurityElement]::Escape($identity.publisher))
$manifest = $manifest.Replace('{{PUBLISHER_DISPLAY_NAME}}', [System.Security.SecurityElement]::Escape($identity.publisherDisplayName))
$manifest = $manifest.Replace('{{DISPLAY_NAME}}', [System.Security.SecurityElement]::Escape($identity.displayName))
$manifest = $manifest.Replace('{{VERSION}}', $Version)
if ($manifest -match '\{\{') { Fail 'AppxManifest.xml has a value left unfilled' }
# utf-8 without a byte order mark
[System.IO.File]::WriteAllText((Join-Path $Layout 'AppxManifest.xml'), $manifest, (New-Object System.Text.UTF8Encoding $false))

# --- 3. resources.pri -------------------------------------------------------

Step 'Indexing the icons (makepri)'
$priConfig = Join-Path $Out 'priconfig.xml'
& $makepri createconfig /cf $priConfig /dq en-US /pv 10.0.0 /o | Out-Host
if ($LASTEXITCODE -ne 0) { Fail 'makepri createconfig failed' }
& $makepri new /pr $Layout /cf $priConfig /mn (Join-Path $Layout 'AppxManifest.xml') /of (Join-Path $Layout 'resources.pri') /o | Out-Host
if ($LASTEXITCODE -ne 0) { Fail 'makepri new failed' }

# --- 4. pack ----------------------------------------------------------------

Step 'Packing (makeappx)'
$package = Join-Path $Out "PumpDash_$($Version)_x64.msix"
& $makeappx pack /d $Layout /p $package /o | Out-Host
if ($LASTEXITCODE -ne 0) { Fail 'makeappx pack failed' }

# --- optional: test signing -------------------------------------------------

if ($TestSign) {
  Step 'Test-signing for a local install'
  $signtool = Find-SdkTool 'signtool.exe'
  $subject = $identity.publisher
  $cert = Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.Subject -eq $subject -and $_.NotAfter -gt (Get-Date) } | Select-Object -First 1
  if (-not $cert) {
    $cert = New-SelfSignedCertificate -Type Custom -Subject $subject -KeyUsage DigitalSignature `
      -FriendlyName 'PumpDash MSIX test signing' -CertStoreLocation Cert:\CurrentUser\My `
      -TextExtension @('2.5.29.37={text}1.3.6.1.5.5.7.3.3', '2.5.29.19={text}')
  }
  $cer = Join-Path $Out 'PumpDash-test-signing.cer'
  Export-Certificate -Cert $cert -FilePath $cer | Out-Null
  & $signtool sign /fd SHA256 /sha1 $cert.Thumbprint $package | Out-Host
  if ($LASTEXITCODE -ne 0) { Fail 'signtool sign failed' }
  Write-Host ''
  Write-Host 'To install this test build, trust the certificate once (admin PowerShell):' -ForegroundColor Yellow
  Write-Host "  Import-Certificate -FilePath `"$cer`" -CertStoreLocation Cert:\LocalMachine\TrustedPeople"
  Write-Host 'then:'
  Write-Host "  Add-AppxPackage -Path `"$package`""
  Write-Host 'Uninstall the NSIS-installed PumpDash first; the two would share the same data folder name.' -ForegroundColor Yellow
  Write-Host 'Do not upload a test-signed package; build again without -TestSign for the Store.' -ForegroundColor Yellow
}

Step 'Done'
Write-Host "Package: $package"
if (-not $TestSign) {
  Write-Host 'Upload it in Partner Center > your app > Submission > Packages.'
}
