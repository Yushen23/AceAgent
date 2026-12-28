param([string]$Output = 'dist')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$target=Join-Path (Join-Path (Get-Location) $Output) 'AceAgent'
if(Test-Path -LiteralPath $target){throw "Output exists. Select a fresh output directory."}
& .\venv\Scripts\python.exe -m PyInstaller --log-level WARN --distpath $Output AceAgent.spec
if ($LASTEXITCODE -ne 0){throw 'Build failed'}
$sample=Join-Path $target 'examples\real'
New-Item -ItemType Directory -Path $sample | Out-Null
foreach($file in @('record.json','report.md','trials.csv')+(1..12 | ForEach-Object {'T{0:000}.npz' -f $_})){
    Copy-Item -LiteralPath (Join-Path 'examples\real' $file) -Destination $sample
}
Copy-Item -LiteralPath 'examples\study02' -Destination (Join-Path $target 'examples\study02') -Recurse
Copy-Item -LiteralPath 'examples\mesh03' -Destination (Join-Path $target 'examples\mesh03') -Recurse
Copy-Item -LiteralPath 'examples\explore04' -Destination (Join-Path $target 'examples\explore04') -Recurse
$env:QT_QPA_PLATFORM='offscreen'
$p=Start-Process -FilePath (Join-Path $target 'AceAgent.exe') -ArgumentList '--smoke-test' -WindowStyle Hidden -Wait -PassThru
if ($p.ExitCode -ne 0) {throw 'Smoke failed'}
Write-Output "Release verified at $target"
