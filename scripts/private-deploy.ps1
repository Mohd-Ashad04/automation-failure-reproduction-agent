param(
    [Parameter(Mandatory=$true)]
    [ValidateSet('init','start','stop','backup','restore-check','status')]
    [string]$Action,
    [string]$OpenSSL = 'openssl',
    [string]$PgBin = ''
)
$ErrorActionPreference = 'Stop'
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this private deployment as a normal non-elevated user.'
}
$repo = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $repo
$state = Join-Path $repo '.afra_private'
if (-not (Test-Path -LiteralPath $state)) { New-Item -ItemType Directory -Path $state | Out-Null }
if ((Get-Item -LiteralPath $state).Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'Private state must not be a link.'
}
# All generated keys, configuration, database data, backups and logs inherit this ACL.
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
$owner = ([Security.Principal.NTAccount](Get-Acl -LiteralPath $state).Owner).Translate([Security.Principal.SecurityIdentifier])
if ($owner.Value -ne $sid.Value) { throw 'Private state must be owned by the operating user; inspect ownership before proceeding.' }
& icacls $state /inheritance:r /grant:r "*$($sid.Value):(OI)(CI)F" | Out-Null
if ($LASTEXITCODE) { throw 'Unable to restrict private state permissions.' }
foreach ($entry in (Get-Acl -LiteralPath $state).Access) {
    $entrySid = $entry.IdentityReference.Translate([Security.Principal.SecurityIdentifier])
    if ($entrySid.Value -ne $sid.Value) {
        & icacls $state /remove:g "*$($entrySid.Value)" | Out-Null
        if ($LASTEXITCODE) { throw 'Unexpected private state permissions.' }
    }
}
if (-not $PgBin) { $PgBin = Split-Path -Parent (Get-Command pg_ctl -ErrorAction Stop).Source }
$python = Join-Path $state 'venv\Scripts\python.exe'
if ($Action -eq 'init') {
    if (Test-Path -LiteralPath (Join-Path $state 'pgdata')) { throw 'Existing private cluster: initialization refused.' }
    & '.\.venv\Scripts\python.exe' -m venv (Join-Path $state 'venv')
    if ($LASTEXITCODE) { throw 'Virtual environment creation failed.' }
    & $python -m pip install --disable-pip-version-check --index-url https://pypi.org/simple --no-deps -r deployment/requirements-private.txt
    if ($LASTEXITCODE) { throw 'Dependency installation failed.' }
    & $python -m pip install --disable-pip-version-check --no-deps --no-build-isolation .
    if ($LASTEXITCODE) { throw 'Application installation failed.' }
}
if (-not (Test-Path -LiteralPath $python)) { throw 'Run init before deployment actions.' }
& $python scripts/private_deploy.py $Action --pg-bin $PgBin --openssl $OpenSSL
exit $LASTEXITCODE
