<#
.SYNOPSIS
    Verifies a built Alteryx Platform SDK v2 .yxi Tool Installer archive against packaging quality gates.

.DESCRIPTION
    Opens the .yxi file as a ZIP archive and validates:
      1. Root Config.xml matches expected Name, ToolVersion, CategoryName, Author (case-sensitive), non-empty Description, and Icon="icon.png".
      2. Root icon.png exists.
      3. <ToolFolder>/ contains <ToolFolder>Config.xml (with expected <Example><File>), manifest.json, main.pyz, icon.png, index.html, app.js, runtime.js, and site-packages/ayx_plugins/...
      4. All 9 localized Samples/{de,en,es,fr,it,ja,pt,xx,zh}/02 Learn_one_tool_at_a_time/<Category>/<Tool> Example Workflow.yxmd entries exist and reference Plugin="<ToolFolder>".
      5. Bundled sample dataset exists under Samples/data/<Tool>/ (unless -SkipSampleDataCheck is set).
      6. Zero leaked/unpruned files (.git, .github, anchored ^Resources(/|$), *.bak, __pycache__, *.pyc, *.pyo, ayx_python_sdk/docs/, site-packages/bin/magika.exe).

.PARAMETER YxiPath
    Path to the generated .yxi package.

.PARAMETER ExpectedName
    Expected package Name in root Config.xml (e.g., "HTML Report").

.PARAMETER ExpectedToolName
    Expected tool name used for <ToolFolder> and sample paths (e.g., "HTMLReport").

.PARAMETER ExpectedVersion
    Expected 3-part semantic version in Config.xml (e.g., "1.0.0").

.PARAMETER ExpectedCategory
    Expected CategoryName in Config.xml and sample folder name (e.g., "Laboratory").

.PARAMETER ExpectedAuthor
    Optional expected Author in Config.xml (case-sensitive comparison).

.PARAMETER SkipSampleDataCheck
    Skip Gate 5 if the tool does not bundle sample data files under Samples/data/<ToolName>/.
#>
[CmdletBinding()]
param (
    [Parameter(Mandatory = $true)]
    [string]$YxiPath,

    [Parameter(Mandatory = $true)]
    [string]$ExpectedName,

    [Parameter(Mandatory = $true)]
    [string]$ExpectedToolName,

    [Parameter(Mandatory = $true)]
    [string]$ExpectedVersion,

    [Parameter(Mandatory = $true)]
    [string]$ExpectedCategory,

    [Parameter(Mandatory = $false)]
    [string]$ExpectedAuthor,

    [Parameter(Mandatory = $false)]
    [string]$ExpectedExampleName,

    [Parameter(Mandatory = $false)]
    [switch]$SkipSampleDataCheck
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.IO.Compression.FileSystem

$resolvedYxi = (Resolve-Path -LiteralPath $YxiPath).Path
$versionSlug = $ExpectedVersion -replace '\.', '_'
$toolFolder  = "${ExpectedToolName}_${versionSlug}"
$requiredLocales = @("de", "en", "es", "fr", "it", "ja", "pt", "xx", "zh")
$exampleFileName = if ($ExpectedExampleName) { $ExpectedExampleName } else { "${ExpectedToolName} Example Workflow.yxmd" }
$expectedExampleRelPath = "${ExpectedCategory}\${exampleFileName}"

$failures = New-Object System.Collections.Generic.List[string]
$passes   = New-Object System.Collections.Generic.List[string]

$zip = [System.IO.Compression.ZipFile]::OpenRead($resolvedYxi)
try {
    $entries = @($zip.Entries | ForEach-Object { $_.FullName -replace '\\', '/' })

    # Gate 1: Root Config.xml validation (case-sensitive -cne)
    $configEntry = $zip.Entries | Where-Object { ($_.FullName -replace '\\', '/') -ieq 'Config.xml' } | Select-Object -First 1
    if (-not $configEntry) {
        $failures.Add("Gate 1: Missing Config.xml at archive root.")
    }
    else {
        $reader = New-Object System.IO.StreamReader($configEntry.Open())
        try {
            [xml]$cfg = $reader.ReadToEnd()
        }
        finally {
            $reader.Dispose()
        }

        $meta = $cfg.AlteryxJavaScriptPlugin.Properties.MetaInfo
        if (-not $meta) {
            $failures.Add("Gate 1: Config.xml is missing Properties/MetaInfo.")
        }
        else {
            $g1Start = $failures.Count
            if ($meta.Name -cne $ExpectedName) {
                $failures.Add("Gate 1: Config.xml Name '$($meta.Name)' does not match expected '$ExpectedName'.")
            }
            if ($meta.ToolVersion -cne $ExpectedVersion) {
                $failures.Add("Gate 1: Config.xml ToolVersion '$($meta.ToolVersion)' does not match expected '$ExpectedVersion'.")
            }
            if ($meta.CategoryName -cne $ExpectedCategory) {
                $failures.Add("Gate 1: Config.xml CategoryName '$($meta.CategoryName)' does not match expected '$ExpectedCategory'.")
            }
            if ($ExpectedAuthor -and ($meta.Author -cne $ExpectedAuthor)) {
                $failures.Add("Gate 1: Config.xml Author '$($meta.Author)' does not match expected '$ExpectedAuthor'.")
            }
            elseif ([string]::IsNullOrWhiteSpace($meta.Author)) {
                $failures.Add("Gate 1: Config.xml Author is empty.")
            }
            if ([string]::IsNullOrWhiteSpace($meta.Description)) {
                $failures.Add("Gate 1: Config.xml Description is empty.")
            }
            if ($meta.Icon -cne "icon.png") {
                $failures.Add("Gate 1: Config.xml Icon '$($meta.Icon)' must be 'icon.png'.")
            }
            if ($failures.Count -eq $g1Start) {
                $passes.Add("Gate 1: Root Config.xml metadata verified ($ExpectedName v$ExpectedVersion, $ExpectedCategory).")
            }
        }
    }

    # Gate 2: Root icon.png
    if ($entries -contains "icon.png") {
        $passes.Add("Gate 2: Root icon.png present.")
    }
    else {
        $failures.Add("Gate 2: Missing icon.png at archive root.")
    }

    # Gate 3: <ToolFolder>/ core assets & <Example><File>
    $requiredToolFiles = @(
        "$toolFolder/${toolFolder}Config.xml",
        "$toolFolder/manifest.json",
        "$toolFolder/main.pyz",
        "$toolFolder/icon.png",
        "$toolFolder/index.html",
        "$toolFolder/app.js",
        "$toolFolder/runtime.js"
    )
    $g3Start = $failures.Count
    foreach ($reqFile in $requiredToolFiles) {
        if ($entries -notcontains $reqFile) {
            $failures.Add("Gate 3: Missing required tool asset: $reqFile")
        }
    }

    $pluginFiles = @($entries | Where-Object { $_ -like "$toolFolder/site-packages/ayx_plugins/*" })
    if ($pluginFiles.Count -eq 0) {
        $failures.Add("Gate 3: Missing backend package under $toolFolder/site-packages/ayx_plugins/.")
    }

    $toolCfgEntry = $zip.Entries | Where-Object { ($_.FullName -replace '\\', '/') -ieq "$toolFolder/${toolFolder}Config.xml" } | Select-Object -First 1
    if ($toolCfgEntry) {
        $sr = New-Object System.IO.StreamReader($toolCfgEntry.Open())
        try {
            [xml]$toolCfg = $sr.ReadToEnd()
        }
        finally {
            $sr.Dispose()
        }
        $exampleFile = $toolCfg.AlteryxJavaScriptPlugin.Properties.MetaInfo.Example.File
        if ($exampleFile -cne $expectedExampleRelPath) {
            $failures.Add("Gate 3: ${toolFolder}Config.xml <Example><File> '$exampleFile' does not match expected '$expectedExampleRelPath'.")
        }
    }

    if ($failures.Count -eq $g3Start) {
        $passes.Add("Gate 3: Tool folder '$toolFolder/' assets, ayx_plugins backend, and <Example> link verified.")
    }

    # Gate 4: All 9 localized sample workflows under 02 Learn_one_tool_at_a_time/<Category>/
    $missingLocales = New-Object System.Collections.Generic.List[string]
    $badPluginRefs  = New-Object System.Collections.Generic.List[string]
    foreach ($loc in $requiredLocales) {
        $sampleRel = "Samples/$loc/02 Learn_one_tool_at_a_time/$ExpectedCategory/$exampleFileName"
        $sampleEntry = $zip.Entries | Where-Object { ($_.FullName -replace '\\', '/') -eq $sampleRel } | Select-Object -First 1
        if (-not $sampleEntry) {
            $missingLocales.Add($loc)
        }
        else {
            $sr = New-Object System.IO.StreamReader($sampleEntry.Open())
            try {
                $sampleXml = $sr.ReadToEnd()
            }
            finally {
                $sr.Dispose()
            }
            if ($sampleXml -notlike "*Plugin=`"$toolFolder`"*") {
                $badPluginRefs.Add($loc)
            }
        }
    }

    if ($missingLocales.Count -gt 0) {
        $failures.Add("Gate 4: Missing sample workflow for locales: $($missingLocales -join ', ')")
    }
    elseif ($badPluginRefs.Count -gt 0) {
        $failures.Add("Gate 4: Sample workflow missing Plugin=`"$toolFolder`" for locales: $($badPluginRefs -join ', ')")
    }
    else {
        $passes.Add("Gate 4: All 9 localized sample workflows present and reference Plugin=`"$toolFolder`".")
    }

    # Gate 5: Bundled sample dataset under Samples/data/<ToolName>/
    if (-not $SkipSampleDataCheck) {
        $sampleDataEntries = @($entries | Where-Object { $_ -like "Samples/data/$ExpectedToolName/*" -and -not $_.EndsWith("/") })
        if ($sampleDataEntries.Count -eq 0) {
            $failures.Add("Gate 5: No bundled sample dataset found under Samples/data/$ExpectedToolName/.")
        }
        else {
            $passes.Add("Gate 5: Bundled sample dataset present ($($sampleDataEntries.Count) file(s) under Samples/data/$ExpectedToolName/).")
        }
    }
    else {
        $passes.Add("Gate 5: Sample dataset check skipped (-SkipSampleDataCheck).")
    }

    # Gate 6: Leak & pruning check (anchored ^Resources(/|$) to avoid ayx_python_sdk/.../resources/)
    $leaked = @($entries | Where-Object {
        $_ -match '(^|/)\.git(/|$)' -or
        $_ -match '(^|/)\.github(/|$)' -or
        $_ -match '^Resources(/|$)' -or
        $_ -match '\.bak$' -or
        $_ -match '(^|/)__pycache__(/|$)' -or
        $_ -match '\.py[co]$' -or
        $_ -match '(^|/)ayx_python_sdk/docs(/|$)' -or
        $_ -match '(^|/)site-packages/bin/magika\.exe$'
    })

    if ($leaked.Count -gt 0) {
        $sampleLeaks = ($leaked | Select-Object -First 10) -join ', '
        $failures.Add("Gate 6: Leaked or unpruned files detected ($($leaked.Count) total; first 10: $sampleLeaks)")
    }
    else {
        $passes.Add("Gate 6: Zero leaked or unpruned files (.git, .github, ^Resources, *.bak, __pycache__, docs, bin/magika.exe).")
    }
}
finally {
    $zip.Dispose()
}

foreach ($p in $passes) {
    Write-Output "[PASS] $p"
}
foreach ($f in $failures) {
    Write-Output "[FAIL] $f"
}

if ($failures.Count -gt 0) {
    exit 1
}
Write-Output "SDK YXI verification passed."
exit 0
