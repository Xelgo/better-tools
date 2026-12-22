param(
    [Parameter(Mandatory)][string]$Root,
    [string]$Skills = "$PSScriptRoot/../.tools/cc-1c-skills/.claude/skills"
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path -LiteralPath $Root).Path
$compiler = Get-Content -LiteralPath "$Skills/meta-compile/scripts/meta-compile.ps1" -Raw -Encoding utf8
$types = [regex]::Match($compiler, '(?s)\$validTypes\s*=\s*@\((.*?)\)').Groups[1].Value
$kinds = [regex]::Matches($types, '"(\w+)"') | ForEach-Object { $_.Groups[1].Value }
if ($kinds.Count -lt 38) { throw "Cannot determine meta-compile coverage" }
$config = [xml](Get-Content -LiteralPath "$Root/Configuration.xml" -Raw -Encoding utf8)
$registered = $config.DocumentElement.Configuration.ChildObjects.ChildNodes.LocalName
foreach ($kind in $kinds) {
    if ($kind -notin $registered) { throw "Missing compiler kind $kind" }
}
$script:failures = 0
$script:checked = 0
function Invoke-MetadataValidator([string]$Kind, [string]$Target) {
    $script:checked++
    $global:LASTEXITCODE = 0
    $result = & "$Skills/$Kind-validate/scripts/$Kind-validate.ps1" -Path $Target *>&1
    $code = $LASTEXITCODE
    $details = ($result | Out-String)
    if ($code -ne 0 -or $details -match '\[ERROR\]|\[FAIL\]') {
        $script:failures++
        Write-Output "$Kind failed $code $Target"
        Write-Output $details
    } elseif ($details -match '\[WARN\]') {
        Write-Output "$Kind warnings $Target"
        Write-Output ($details -split "`n" | Where-Object { $_ -match '\[WARN\]' })
    }
}
Invoke-MetadataValidator cf $Root
$descriptors = @()
foreach ($file in Get-ChildItem -LiteralPath $Root -File -Recurse -Filter '*.xml') {
    if ($file.FullName -match '[\\/]\.build[\\/]' -or $file.DirectoryName -eq $Root) { continue }
    if ($file.Directory.Name -eq 'Ext') {
        switch ($file.Name) {
            'Form.xml' { Invoke-MetadataValidator form $file.FullName }
            'Template.xml' {
                $body = Get-Content -LiteralPath $file.FullName -Raw
                if ($body -match '<Help ') { continue }
                $kind = if ($body -match 'DataCompositionSchema') { 'skd' } else { 'mxl' }
                Invoke-MetadataValidator $kind $file.FullName
            }
            'Rights.xml' { Invoke-MetadataValidator role $file.FullName }
        }
        continue
    }
    $xml = [xml](Get-Content -LiteralPath $file.FullName -Raw -Encoding utf8)
    $type = $xml.DocumentElement.FirstChild.LocalName
    if ($type -eq 'Subsystem') { Invoke-MetadataValidator subsystem $file.FullName }
    elseif ($type -eq 'XDTOPackage') { Invoke-MetadataValidator xdto $file.FullName }
    elseif ($type -in ($kinds + @('Table','Template','Form','Role','Language','StyleItem','Style','Bot','IntegrationService','PaletteColor'))) {
        $descriptors += $file.FullName
    }
}
Invoke-MetadataValidator meta ($descriptors -join '|')
Write-Output "$($kinds.Count) compiler kinds, $($descriptors.Count) descriptors, $checked validator calls, $failures failures"
if ($failures) { exit 1 }

