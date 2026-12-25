<#
  Points the semantic model's DataFolder parameter at this clone's data folder.
  Run once after cloning or copying the repo to the Windows machine, before opening AerovantIC.pbip:

      powershell -ExecutionPolicy Bypass -File powerbi\setup\Set-DataFolder.ps1

  Optional: -DataFolder "D:\somewhere\data" to point at another copy of the data.
#>
param([string]$DataFolder)

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if (-not $DataFolder) { $DataFolder = Join-Path $repo "data" }
$DataFolder = $DataFolder.TrimEnd('\')

foreach ($sub in @("processed", "synthetic")) {
    if (-not (Test-Path (Join-Path $DataFolder $sub))) {
        Write-Error "Missing $sub folder under $DataFolder. Is this the repo's data folder?"; exit 1
    }
}

$expr = Join-Path $repo "powerbi\AerovantIC.SemanticModel\definition\expressions.tmdl"
$text = [IO.File]::ReadAllText($expr)
$new = [regex]::Replace($text, 'expression DataFolder = "[^"]*"', { param($m) 'expression DataFolder = "' + $DataFolder + '"' })
[IO.File]::WriteAllText($expr, $new, (New-Object Text.UTF8Encoding $false))
Write-Host "DataFolder set to $DataFolder"
Write-Host "Now open powerbi\AerovantIC.pbip in Power BI Desktop and click Refresh."
