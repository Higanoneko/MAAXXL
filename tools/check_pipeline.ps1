# 从任意目录运行仓库要求的五项检查。失败时保留原始输出和退出码。
$ErrorActionPreference = 'Stop'
$oldCache = $env:npm_config_cache
$oldFramework = $env:MAAFW_VERSION
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $env:npm_config_cache = Join-Path $PWD '.gate-npm-cache'
    $python = Join-Path $PWD '.venv/Scripts/python.exe'

    & $python tools/clean_mpe.py
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    Write-Host '[1/5] Pipeline references'
    & $python tools/validate_refs.py assets/resource
    if ($LASTEXITCODE) { exit $LASTEXITCODE }

    Write-Host '[2/5] Schema'
    & $python tools/validate_schema.py --schema-dir deps/tools --resource-dirs assets/resource --interface-files assets/interface.json
    if ($LASTEXITCODE) { exit $LASTEXITCODE }

    Write-Host '[3/5] Maa Tools'
    $env:MAAFW_VERSION = & $python tools/maafw_release.py verify
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    Write-Host "MaaFramework $env:MAAFW_VERSION"
    node tools/app_icon.mjs
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    npm run maa:prepare
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    npx --no-install @nekosu/maa-tools check
    if ($LASTEXITCODE) { exit $LASTEXITCODE }

    Write-Host '[4/5] pytest'
    $tests = if (Test-Path -LiteralPath 'DevDocs/evidence' -PathType Container) { 'tests' } else { '@tests/ci.txt' }
    & $python -m pytest -q -p no:cacheprovider $tests
    if ($LASTEXITCODE) { exit $LASTEXITCODE }

    Write-Host '[5/5] Project Interface'
    & $python tools/check_interface.py
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    & $python tools/pipeline_catalog.py --check
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
}
finally {
    $env:npm_config_cache = $oldCache
    $env:MAAFW_VERSION = $oldFramework
    Pop-Location
}
