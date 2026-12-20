$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    python -X utf8 tools/build.py
    if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
    python -X utf8 tools/build_argo.py
    if ($LASTEXITCODE -ne 0) { throw 'ARGO build failed' }
    python -X utf8 tools/update_release_disk.py
    if ($LASTEXITCODE -ne 0) { throw 'Release disk update failed' }
} finally {
    Pop-Location
}
