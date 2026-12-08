<#
.SYNOPSIS
    Tests, builds, prunes, packages, and verifies the HTMLReport_v<Version>.yxi Tool Installer.
#>
[CmdletBinding()]
param (
    [Parameter(Mandatory = $false)]
    [string]$Version = "1.0.0",

    [Parameter(Mandatory = $false)]
    [string]$PythonPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

$PackageName  = "HTML Report"
$ToolName     = "HTMLReport"
$YxiFileName  = "${ToolName}_v${Version}.yxi"
$ExampleName  = "HTML Report Example Workflow.yxmd"
$CategoryName = "Laboratory"
$Author       = "Florian CARRIER"

$Root = Split-Path -Parent $PSScriptRoot
if (-not $PythonPath) {
    $venvPython = Join-Path $Root ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $venvPython) {
        $PythonPath = $venvPython
    }
    else {
        $PythonPath = (Get-Command python -ErrorAction Stop).Source
    }
}

$versionSlug = $Version -replace '\.', '_'
$toolFolder  = "${ToolName}_${versionSlug}"

# 1. Sync version in ayx_workspace.json
$workspacePath = Join-Path $Root "ayx_workspace.json"
$workspace = Get-Content -LiteralPath $workspacePath -Raw -Encoding UTF8 | ConvertFrom-Json
$workspace.tool_version = $Version
$workspace.tools.$ToolName.configuration.version = $Version
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($workspacePath, ($workspace | ConvertTo-Json -Depth 12), $utf8NoBom)

# 2. Conditional SUBST if workspace path contains spaces (ayx_plugin_cli 1.4.0 workaround)
$substDrive = $null
$workRoot   = $Root
if ($Root -match '\s') {
    $usedLetters = @((Get-PSDrive -PSProvider FileSystem).Name)
    foreach ($code in [int][char]'Z'..[int][char]'D') {
        $letter = [string][char]$code
        if ($letter -notin $usedLetters) {
            $substDrive = "${letter}:"
            break
        }
    }
    if (-not $substDrive) {
        throw "No free drive letter available for SUBST workaround."
    }
    & subst $substDrive $Root
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to map SUBST drive $substDrive to $Root."
    }
    $workRoot = "$substDrive\"
    if ($PythonPath.StartsWith($Root, [System.StringComparison]::OrdinalIgnoreCase)) {
        $PythonPath = $substDrive + $PythonPath.Substring($Root.Length)
    }
}

try {
    Push-Location -LiteralPath $workRoot
    try {
        # 3. Unit tests & React UI production build
        & $PythonPath -m pytest .\backend\tests -p no:cacheprovider
        if ($LASTEXITCODE -ne 0) { throw "pytest failed." }

        & npm run build --prefix ".\ui\$ToolName"
        if ($LASTEXITCODE -ne 0) { throw "UI build failed." }

        # 4. Cache hygiene for ayx_plugin_cli
        $cacheDist = Join-Path $workRoot ".ayx_cli.cache\dist"
        if (Test-Path -LiteralPath $cacheDist) {
            Get-ChildItem -LiteralPath $cacheDist -Filter "ayx_plugins*" -Force -ErrorAction SilentlyContinue |
                Remove-Item -Recurse -Force

            $reqThirdParty = Join-Path $workRoot "backend\requirements-thirdparty.txt"
            $sdkInit       = Join-Path $cacheDist "ayx_python_sdk\__init__.py"
            if ((Test-Path -LiteralPath $reqThirdParty) -and (Test-Path -LiteralPath $sdkInit)) {
                if ((Get-Item -LiteralPath $reqThirdParty).LastWriteTimeUtc -gt (Get-Item -LiteralPath $sdkInit).LastWriteTimeUtc) {
                    Remove-Item -LiteralPath $cacheDist -Recurse -Force
                }
            }
        }

        # 5. Generate configs & raw .yxi via ayx_plugin_cli
        $configDir = Join-Path $workRoot "configuration"
        if (-not (Test-Path -LiteralPath $configDir)) {
            New-Item -ItemType Directory -Path $configDir -Force | Out-Null
        }
        & $PythonPath -m ayx_plugin_cli generate-config-files
        if ($LASTEXITCODE -ne 0) { throw "ayx_plugin_cli generate-config-files failed." }

        & $PythonPath -m ayx_plugin_cli create-yxi
        if ($LASTEXITCODE -ne 0) { throw "ayx_plugin_cli create-yxi failed." }
    }
    finally {
        Pop-Location
    }

    # 6. Staging & Enrichment (YXI/)
    $rawYxi  = Join-Path $Root "build\yxi\${PackageName}.yxi"
    $stage   = Join-Path $Root "YXI"
    $outYxi  = Join-Path $Root $YxiFileName

    if (-not (Test-Path -LiteralPath $rawYxi)) {
        throw "Expected raw YXI at $rawYxi not found."
    }
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
    if (Test-Path -LiteralPath $outYxi) { Remove-Item -LiteralPath $outYxi -Force }

    [System.IO.Compression.ZipFile]::ExtractToDirectory($rawYxi, $stage)
    Copy-Item -LiteralPath (Join-Path $Root "Resources\icon.png") -Destination (Join-Path $stage "icon.png") -Force

    # Inject <Example> into <ToolFolder>Config.xml
    $toolConfigPath = Join-Path $stage "${toolFolder}\${toolFolder}Config.xml"
    [xml]$toolCfg = Get-Content -LiteralPath $toolConfigPath -Raw -Encoding UTF8
    $metaInfo = $toolCfg.AlteryxJavaScriptPlugin.Properties.MetaInfo
    $existingExample = $metaInfo.SelectSingleNode("Example")
    if ($existingExample) { [void]$metaInfo.RemoveChild($existingExample) }
    $exNode = $toolCfg.CreateElement("Example")
    $descNode = $toolCfg.CreateElement("Description")
    $descNode.InnerText = "Open Example"
    $fileNode = $toolCfg.CreateElement("File")
    $fileNode.InnerText = "${CategoryName}\${ExampleName}"
    [void]$exNode.AppendChild($descNode)
    [void]$exNode.AppendChild($fileNode)
    [void]$metaInfo.AppendChild($exNode)
    $toolCfg.Save($toolConfigPath)

    # Copy Samples/, strip backups/test outputs, sync tool folder & version in English sample, and localize to 8 other locales
    $srcSamples = Join-Path $Root "Samples"
    $dstSamples = Join-Path $stage "Samples"
    if (Test-Path -LiteralPath $srcSamples) {
        Copy-Item -LiteralPath $srcSamples -Destination $dstSamples -Recurse -Force
        Get-ChildItem -LiteralPath $dstSamples -Filter "*.bak" -File -Recurse -Force |
            Remove-Item -Force
        Get-ChildItem -LiteralPath $dstSamples -Filter "Output" -Directory -Recurse -Force |
            Remove-Item -Recurse -Force
        $enSample = Join-Path $dstSamples "en\02 Learn_one_tool_at_a_time\${CategoryName}\${ExampleName}"
        if (Test-Path -LiteralPath $enSample) {
            $xmlText = Get-Content -LiteralPath $enSample -Raw -Encoding UTF8
            $xmlText = [regex]::Replace($xmlText, 'Plugin="' + [regex]::Escape($ToolName) + '_\d+_\d+_\d+"', "Plugin=`"$toolFolder`"")
            $xmlText = [regex]::Replace($xmlText, 'PluginDir="' + [regex]::Escape($ToolName) + '_\d+_\d+_\d+"', "PluginDir=`"$toolFolder`"")
            $xmlText = [regex]::Replace($xmlText, '<ToolVersion Value="\d+\.\d+\.\d+" />', "<ToolVersion Value=`"$Version`" />")
            [System.IO.File]::WriteAllText($enSample, $xmlText, $utf8NoBom)
        }
        foreach ($lang in @("de", "es", "fr", "it", "ja", "pt", "xx", "zh")) {
            $langDir = Join-Path $dstSamples $lang
            if (-not (Test-Path -LiteralPath $langDir)) {
                Copy-Item -LiteralPath (Join-Path $dstSamples "en") -Destination $langDir -Recurse -Force
            }
        }
    }

    # 7. Safe site-packages pruning
    $sitePackages = Join-Path $stage "${toolFolder}\site-packages"
    if (Test-Path -LiteralPath $sitePackages) {
        Get-ChildItem -LiteralPath $sitePackages -Directory -Recurse -Force -Filter "__pycache__" |
            Remove-Item -Recurse -Force
        Get-ChildItem -LiteralPath $sitePackages -File -Recurse -Force |
            Where-Object { $_.Extension -in @(".pyc", ".pyo") } |
            Remove-Item -Force

        $sdkDocs = Join-Path $sitePackages "ayx_python_sdk\docs"
        if (Test-Path -LiteralPath $sdkDocs) { Remove-Item -LiteralPath $sdkDocs -Recurse -Force }

        $spBin = Join-Path $sitePackages "bin"
        if (Test-Path -LiteralPath $spBin) { Remove-Item -LiteralPath $spBin -Recurse -Force }

        Get-ChildItem -LiteralPath $sitePackages -Directory -Recurse -Force |
            Where-Object {
                ($_.Name -in @("tests", "benchmarks", "include")) -and
                ($_.FullName -notmatch '\\ayx_plugins(\\|$)')
            } |
            Sort-Object { $_.FullName.Length } -Descending |
            ForEach-Object {
                if (Test-Path -LiteralPath $_.FullName) { Remove-Item -LiteralPath $_.FullName -Recurse -Force }
            }

        Get-ChildItem -LiteralPath $sitePackages -File -Recurse -Force |
            Where-Object {
                ($_.Extension -in @(".lib", ".a", ".h", ".hpp", ".c", ".cpp", ".pyx", ".pxd")) -and
                ($_.FullName -notmatch '\\ayx_plugins(\\|$)')
            } |
            Remove-Item -Force
    }

    # 8. Repackage with CompressionLevel::Optimal & cleanup
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $stage,
        $outYxi,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $false
    )

    foreach ($tmp in @($stage, (Join-Path $Root "build"), (Join-Path $Root "main.pyz"), (Join-Path $Root "backend\build"))) {
        if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
    }
    Get-ChildItem -LiteralPath (Join-Path $Root "backend") -Directory -Filter "*.egg-info" -Force -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force
    $gitDir = Join-Path $Root ".git"
    Get-ChildItem -LiteralPath $Root -Filter "*.bak" -File -Recurse -Force |
        Where-Object { $_.FullName -notlike "${gitDir}*" } |
        Remove-Item -Force

    # 9. Automated archive verification
    & (Join-Path $PSScriptRoot "Test-YXI.ps1") `
        -YxiPath $outYxi `
        -ExpectedName $PackageName `
        -ExpectedToolName $ToolName `
        -ExpectedExampleName $ExampleName `
        -ExpectedVersion $Version `
        -ExpectedCategory $CategoryName `
        -ExpectedAuthor $Author
    if ($LASTEXITCODE -ne 0) { throw "Test-YXI.ps1 verification failed." }
}
finally {
    if ($substDrive) {
        & subst $substDrive /D | Out-Null
    }
}
