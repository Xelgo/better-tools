#requires -Version 7.4
<#
.SYNOPSIS
Собирает и устанавливает локальную dev-версию BetterTools для Windows.
.EXAMPLE
pwsh -File scripts/build-dev.ps1
.EXAMPLE
pwsh -File scripts/build-dev.ps1 -Workspace 'C:\Users\USER\Documents\ERP_TEST' -BuildOnly
.NOTES
Нужны Git, Python 3.11+, Node.js 24.14.0 с npm и Rust с target wasm32-unknown-unknown.
Путь рабочей области по умолчанию берётся из последней открытой области стартера.
Сохранённая сборка продолжается автоматически. При конфликте разрешите его в src, выполните там git add и запустите скрипт снова.
Перед установкой скрипт закрывает окна установленной IDE и стартера без подтверждения.
Через 5 секунд оставшиеся процессы завершаются принудительно. Несохранённые правки могут потеряться.
После проверки открываются прежние рабочие области. -BuildOnly не прерывает сеанс и оставляет ZIP и SHA256.
#>
[CmdletBinding()]
param(
    [string] $Workspace,
    [switch] $BuildOnly,
    [switch] $Resume
)

$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw 'Этот скрипт предназначен для локальной установки BetterTools в Windows.' }

function Invoke-Checked {
    param([string] $Program, [string[]] $Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Код выхода ${LASTEXITCODE}: $Program $($Arguments -join ' ')" }
}

function Invoke-Git {
    param([string] $Directory, [string[]] $Arguments)
    Invoke-Checked git (@('-C', $Directory, '-c', 'core.longpaths=true') + $Arguments)
}

function Save-BuildState {
    param([string] $Path, [psobject] $State)
    $pending = "$Path.tmp"
    try {
        $State | ConvertTo-Json | Set-Content -LiteralPath $pending -Encoding utf8
        [IO.File]::Move($pending, $Path, $true)
    } finally {
        if (Test-Path -LiteralPath $pending) { Remove-Item -LiteralPath $pending }
    }
}

function Move-OrphanedBuildSource {
    param([string] $Source)
    $item = Get-Item -LiteralPath $Source -Force
    if (!$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        (Test-Path -LiteralPath (Join-Path $Source '.git'))) {
        throw "Проверьте рабочую копию в $Source. Скрипт перенесёт только каталог без .git."
    }
    $name = "src-leftover-$([Guid]::NewGuid().ToString('N').Substring(0, 8))"
    Rename-Item -LiteralPath $item.FullName -NewName $name
    Write-Host "Остатки прежней сборки сохранены в $(Join-Path $item.Parent.FullName $name)."
}

function Invoke-Starter {
    param([string] $Program, [string[]] $Arguments)
    $info = [Diagnostics.ProcessStartInfo]::new($Program)
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = [Text.Encoding]::UTF8
    $info.StandardErrorEncoding = [Text.Encoding]::UTF8
    foreach ($item in @('--cli') + $Arguments) { $info.ArgumentList.Add($item) }
    $process = [Diagnostics.Process]::Start($info)
    try {
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        $process.WaitForExit()
        if ($process.ExitCode -ne 0) { throw $stderr.GetAwaiter().GetResult().Trim() }
        $stdout.GetAwaiter().GetResult() | ConvertFrom-Json
    } finally {
        $process.Dispose()
    }
}

function Wait-ForWindow {
    param([Diagnostics.Process] $Process, [string] $TitlePattern)
    $deadline = [DateTime]::UtcNow.AddSeconds(45)
    while ([DateTime]::UtcNow -lt $deadline) {
        $Process.Refresh()
        if ($Process.HasExited) { throw "Приложение завершилось с кодом $($Process.ExitCode)." }
        if ($Process.MainWindowTitle -like $TitlePattern) { return }
        Start-Sleep -Milliseconds 250
    }
    throw "Не появилось окно приложения: $TitlePattern"
}

function Get-DevProcesses {
    param([string] $Install)
    # Only this user's installed applications in the current desktop session.
    $session = [Diagnostics.Process]::GetCurrentProcess().SessionId
    $prefix = [regex]::Escape($Install)
    Get-Process 'Better Tools Starter', 'Better Tools IDE' -ErrorAction SilentlyContinue |
        Where-Object { $_.SessionId -eq $session -and (
            $_.Path -match "^$prefix\\IDE\\better-tools-ide-[\d.]+\\Better Tools IDE\.exe$" -or
            $_.Path -match "^$prefix\\better-tools-starter-[\d.]+\\Better Tools Starter\.exe$"
        ) }
}

function Get-OpenWorkspaces {
    param([Diagnostics.Process[]] $Applications)
    $ids = @($Applications | Where-Object ProcessName -eq 'Better Tools IDE' | ForEach-Object Id)
    if (!$ids.Count) { return }
    # Both direct launches and starter launches pass the resolved root to the reader.
    # Only its immediate parent is the IDE. A py launcher can have another Python child.
    foreach ($reader in Get-Process 'py', 'python*' -ErrorAction SilentlyContinue) {
        if ($reader.Parent.Id -notin $ids) { continue }
        if ($reader.CommandLine -match '\bapp\.py"?\s+(?:--electron-bsl|--native\s+--stdio-parent)\s+"?([^"]+)"?$') {
            $root = $Matches[1]
            if ([IO.Path]::IsPathFullyQualified($root)) { $root }
        }
    }
}

function Stop-DevApplications {
    param([Diagnostics.Process[]] $Applications)
    foreach ($process in $Applications) {
        if (!$process.HasExited -and $process.MainWindowHandle) { [void] $process.CloseMainWindow() }
    }
    $deadline = [DateTime]::UtcNow.AddSeconds(5)
    foreach ($process in $Applications) {
        $remaining = [Math]::Max(0, [int] ($deadline - [DateTime]::UtcNow).TotalMilliseconds)
        if (!$process.HasExited -and !$process.WaitForExit($remaining)) {
            Write-Host "Принудительное завершение $($process.ProcessName) ($($process.Id))."
            try { $process.Kill() } catch [InvalidOperationException] {
                if (!$process.HasExited) { throw }
            }
            if (!$process.WaitForExit(5000)) { throw "Не завершился процесс $($process.Id)." }
        }
    }
}

function Get-PackageDigest {
    param([string] $Archive)
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $Archive).Hash.ToLowerInvariant()
    $expected = ((Get-Content -Raw -LiteralPath "$Archive.sha256").Trim() -split '\s+')[0]
    if ($actual -ne $expected) { throw "Контрольная сумма не совпала: $Archive" }
    $actual
}

$repo = Split-Path -Parent $PSScriptRoot
$profileRoot = Join-Path $env:APPDATA 'BetterTools'
$install = Join-Path $profileRoot 'one-c'
$registry = Join-Path $install 'applications.json'
if (!$Workspace) {
    $areas = @(Get-Content -Raw -LiteralPath (Join-Path $install 'launcher.json') | ConvertFrom-Json)
    $Workspace = ($areas | Where-Object path | Sort-Object lastUsed -Descending | Select-Object -First 1).path
}
if (!$Workspace) { throw 'Откройте рабочую область в стартере или укажите её через -Workspace.' }
$workspacePath = (Resolve-Path -LiteralPath $Workspace).ProviderPath
$storage = Join-Path $repo 'ide\packages\desktop\one-c'
$python = (Get-Command py.exe -ErrorAction SilentlyContinue).Source
$pythonPrefix = @('-3', '-B', '-X', 'utf8')
if (!$python) {
    $python = (Get-Command python.exe).Source
    $pythonPrefix = @('-B', '-X', 'utf8')
}
$storageCode = @'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from storage import checked, runtime
print(checked(runtime(Path(sys.argv[2]).resolve()) / "releases" / "dev"))
'@
$dev = Invoke-Checked $python ($pythonPrefix + @('-c', $storageCode, $storage, $workspacePath))
New-Item -ItemType Directory -Force -Path $dev | Out-Null
$src = Join-Path $dev 'src'
$stateFile = Join-Path $dev 'build-state.json'
$scratch = Join-Path $dev 'tmp'
New-Item -ItemType Directory -Force -Path $scratch | Out-Null
$lockPath = Join-Path $dev 'build.lock'
$lock = [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None')

$settings = @{
    TEMP = $scratch
    TMP = $scratch
    TMPDIR = $scratch
    COREPACK_HOME = (Join-Path $dev 'corepack')
    COREPACK_ENABLE_DOWNLOAD_PROMPT = '0'
    ELECTRON_CACHE = (Join-Path $dev 'electron-cache')
    CARGO_TARGET_DIR = (Join-Path $dev 'rust-ide-target')
    ZCODE_DATA_BASE_DIR = $profileRoot
}
$saved = @{}
try {
    foreach ($key in $settings.Keys) {
        $saved[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, $settings[$key], 'Process')
    }
    if (Test-Path -LiteralPath $stateFile -PathType Leaf) {
        $state = Get-Content -Raw -LiteralPath $stateFile | ConvertFrom-Json
        if ($state.Repository -ne $repo) {
            throw 'Сохранённая сборка принадлежит другому репозиторию.'
        }
        Write-Host "Продолжаем сохранённую сборку $($state.Version)."
    } else {
        if ($Resume) { throw "В $dev нет сохранённой сборки. Запустите скрипт без -Resume." }
        if (Test-Path -LiteralPath $src) { Move-OrphanedBuildSource $src }
        $installed = Get-Content -Raw -LiteralPath $registry | ConvertFrom-Json -AsHashtable
        $versions = @($installed.starter) + @($installed.ide.Keys)
        $last = $versions | Where-Object { $_ -match '^0\.0\.[0-9]+$' } |
            ForEach-Object { ([version] $_).Build } | Sort-Object -Descending | Select-Object -First 1
        if ($null -eq $last) {
            if (!$installed.starter) { throw 'Сначала установите BetterTools штатным установщиком.' }
            $last = 125
        }
        $state = [pscustomobject]@{
            Repository = $repo
            Version = "0.0.$([Math]::Max(125, $last) + 1)"
            Main = ''
            Snapshot = ''
            Merged = $false
            PackagesReady = $false
        }

        Invoke-Git $repo @('fetch', 'origin', 'refs/heads/main:refs/remotes/origin/main')
        $state.Main = Invoke-Git $repo @('rev-parse', 'refs/remotes/origin/main')
        $head = Invoke-Git $repo @('rev-parse', 'HEAD')
        $oldIndex = $env:GIT_INDEX_FILE
        $tempIndex = Join-Path $dev "snapshot-$([Guid]::NewGuid().ToString('N')).index"
        try {
            $env:GIT_INDEX_FILE = $tempIndex
            Invoke-Git $repo @('read-tree', $head)
            Invoke-Git $repo @('add', '-A', '--', '.')
            $tree = Invoke-Git $repo @('write-tree')
            $state.Snapshot = Invoke-Git $repo @('-c', 'user.name=BetterTools dev build', '-c', 'user.email=dev-build@localhost',
                'commit-tree', $tree, '-p', $head, '-m', 'Snapshot for local BetterTools build')
        } finally {
            $env:GIT_INDEX_FILE = $oldIndex
            foreach ($file in @($tempIndex, "$tempIndex.lock")) {
                if (Test-Path -LiteralPath $file -PathType Leaf) { Remove-Item -LiteralPath $file }
            }
        }
        Save-BuildState $stateFile $state
    }

    $gitFile = Join-Path $src '.git'
    if ($state.Snapshot -and !$state.Merged) {
        if (!(Test-Path -LiteralPath $gitFile -PathType Leaf)) {
            if (Test-Path -LiteralPath $src) { Move-OrphanedBuildSource $src }
            Invoke-Git $repo @('worktree', 'add', '--detach', $src, $state.Main)
        }
        $mergeHead = Invoke-Git $src @('rev-parse', '--path-format=absolute', '--git-path', 'MERGE_HEAD')
        if (!(Test-Path -LiteralPath $mergeHead -PathType Leaf)) {
            try {
                Invoke-Git $src @('-c', 'user.name=BetterTools dev build', '-c', 'user.email=dev-build@localhost',
                    'merge', '--no-commit', '--no-ff', $state.Snapshot)
            } catch {
                if (!(Invoke-Git $src @('diff', '--name-only', '--diff-filter=U'))) { throw }
            }
        }
        $state.Merged = $true
        Save-BuildState $stateFile $state
    }
    if (!(Test-Path -LiteralPath $gitFile -PathType Leaf)) { throw "Рабочая копия сохранённой сборки недоступна: $src" }

    $conflicts = @(Invoke-Git $src @('diff', '--name-only', '--diff-filter=U'))
    if ($conflicts.Count) {
        throw "Разрешите конфликты в $src, выполните там git add и запустите сборку снова:`n$($conflicts -join "`n")"
    }
    $version = $state.Version
    $arch = switch ([Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()) {
        'X64' { 'x64' }
        'Arm64' { 'arm64' }
        default { throw 'Поддерживаются Windows x64 и arm64.' }
    }
    $archives = @{}
    foreach ($kind in @('starter', 'ide')) {
        $archives[$kind] = Join-Path $dev "better-tools-$kind-$version-win-$arch.zip"
    }
    Write-Host "BetterTools $version, origin/main $($state.Main)"
    $digests = @{}
    if ($state.PackagesReady) {
        try {
            foreach ($kind in @('starter', 'ide')) { $digests[$kind] = Get-PackageDigest $archives[$kind] }
        } catch {
            Write-Warning "Пакеты нужно собрать заново. $($_.Exception.Message)"
            $state.PackagesReady = $false
        }
    }
    if (!$state.PackagesReady) {
        Push-Location (Join-Path $src 'ide')
        try {
            if (!$env:NODE_EXTRA_CA_CERTS) {
                $saved['NODE_EXTRA_CA_CERTS'] = $env:NODE_EXTRA_CA_CERTS
                $caFile = Join-Path $scratch 'windows-ca.pem'
                Invoke-Checked node @('-e', "require('node:fs').writeFileSync(process.argv[1], require('node:tls').getCACertificates('system').join(String.fromCharCode(10)))", $caFile)
                $env:NODE_EXTRA_CA_CERTS = $caFile
            }
            Invoke-Checked npm @('ci', '--omit=dev', '--ignore-scripts', '--no-audit', '--no-fund',
                '--cafile', $env:NODE_EXTRA_CA_CERTS, '--cache', (Join-Path $dev 'npm-cache'))
        } finally { Pop-Location }
        Push-Location (Join-Path $src 'ide\packages\desktop\one-c')
        try { Invoke-Checked $python ($pythonPrefix + @('vendor.py', '--download-grammar')) }
        finally { Pop-Location }
        foreach ($kind in @('starter', 'ide')) {
            Invoke-Checked $python ($pythonPrefix + @((Join-Path $src 'packaging\build.py'), $kind, $version, $dev))
            $digests[$kind] = Get-PackageDigest $archives[$kind]
        }
        $state.PackagesReady = $true
        Save-BuildState $stateFile $state
    }
    if ($BuildOnly) {
        $archives.Values | Sort-Object | ForEach-Object { Write-Host $_ }
        Write-Host 'Для установки готовых пакетов запустите скрипт без -BuildOnly.'
        return
    }

    $installed = Get-Content -Raw -LiteralPath $registry | ConvertFrom-Json -AsHashtable
    $oldStarter = Join-Path $install "better-tools-starter-$($installed.starter)\Better Tools Starter.exe"
    $newStarter = Join-Path $install "better-tools-starter-$version\Better Tools Starter.exe"
    $newIde = Join-Path $install "IDE\better-tools-ide-$version\Better Tools IDE.exe"
    $running = @(Get-DevProcesses $install)
    # Persist before closing so a resumed installation can restore the same session.
    $roots = @(@($state.OpenWorkspaces) + @(Get-OpenWorkspaces $running) |
        Where-Object { $_ } | Sort-Object -Unique)
    $showStarter = $state.ShowStarter -or ($running.ProcessName -contains 'Better Tools Starter')
    $state | Add-Member -Force -NotePropertyName OpenWorkspaces -NotePropertyValue $roots
    $state | Add-Member -Force -NotePropertyName ShowStarter -NotePropertyValue $showStarter
    Save-BuildState $stateFile $state
    Stop-DevApplications $running
    if ($installed.directory -ne (Join-Path $install 'IDE')) {
        Invoke-Starter $oldStarter @('directory', (Join-Path $install 'IDE')) | Out-Null
    }
    $listing = Invoke-Starter $oldStarter @('list')
    if (!$listing.ide.PSObject.Properties[$version]) {
        Invoke-Starter $oldStarter @('install', $dev, 'ide', $version, $digests.ide) | Out-Null
    } elseif ($listing.ide.PSObject.Properties[$version].Value -ne $newIde) {
        throw "IDE $version уже зарегистрирована в другом каталоге."
    }
    if ($listing.starterPath -ne $newStarter) {
        Invoke-Starter $oldStarter @('install', $dev, 'starter', $version, $digests.starter) | Out-Null
    }
    $listing = Invoke-Starter $newStarter @('list')
    if ($listing.starterPath -ne $newStarter -or $listing.ide.PSObject.Properties[$version].Value -ne $newIde) {
        throw "Стартер и IDE $version не зарегистрированы в ожидаемом каталоге."
    }
    $testIde = Start-Process -FilePath $newIde -WorkingDirectory (Split-Path -Parent $newIde) -PassThru
    Wait-ForWindow $testIde '*better tools*'
    Stop-DevApplications @($testIde)

    $testStarter = Start-Process -FilePath $newStarter -WorkingDirectory (Split-Path -Parent $newStarter) -PassThru
    Wait-ForWindow $testStarter '* · better tools'
    Stop-DevApplications @($testStarter)
    foreach ($previous in $listing.ide.PSObject.Properties.Name) {
        if ($previous -match '^0\.0\.[0-9]+$' -and ([version] $previous).Build -ge 126 -and ([version] $previous) -lt ([version] $version)) {
            try {
                Invoke-Starter $newStarter @('remove', $previous) | Out-Null
            } catch {
                Write-Warning "Предыдущая IDE $previous осталась установлена. $($_.Exception.Message)"
            }
        }
    }

    $desktop = [Environment]::GetFolderPath('Desktop')
    $link = Join-Path $desktop 'Better Tools.lnk'
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
    $shortcut.TargetPath = $newStarter
    $shortcut.WorkingDirectory = Split-Path -Parent $newStarter
    $shortcut.Arguments = ''
    $shortcut.IconLocation = "$newStarter,0"
    $shortcut.Save()

    if ((Resolve-Path -LiteralPath $src).ProviderPath -ne $src) { throw "Неожиданный путь сборки: $src" }
    Invoke-Git $repo @('worktree', 'remove', '--force', $src)
    foreach ($archive in $archives.Values) {
        Remove-Item -LiteralPath $archive, "$archive.sha256"
    }
    Remove-Item -LiteralPath $stateFile
    Write-Host "BetterTools $version установлен. Прежние версии стартера можно удалить, когда штатный установщик получит такую команду."
} finally {
    foreach ($key in $saved.Keys) {
        # PowerShell converts an untyped $null to an empty string, which .NET now retains.
        $original = $saved[$key] ?? [NullString]::Value
        [Environment]::SetEnvironmentVariable($key, $original, 'Process')
    }
    $lock.Dispose()
}

# Run with the user's normal environment, outside the build's temporary directories.
$opened = 0
foreach ($root in $roots) {
    try {
        if (![IO.Directory]::Exists($root)) { throw "Папка недоступна." }
        $window = Start-Process -FilePath $newIde -WorkingDirectory (Split-Path -Parent $newIde) -PassThru -Environment @{
            ZCODE_1C_ROOT = $root
            ZCODE_DESKTOP_USER_DATA_DIR = $null
        }
        Wait-ForWindow $window '*better tools*'
        Write-Host "Открыта рабочая область $root"
        $opened++
    } catch {
        Write-Warning "Не удалось открыть «$root». $($_.Exception.Message)"
    }
}
if ($showStarter -or !$opened) {
    $starter = Start-Process -FilePath $newStarter -WorkingDirectory (Split-Path -Parent $newStarter) -PassThru
    Wait-ForWindow $starter '* · better tools'
}
