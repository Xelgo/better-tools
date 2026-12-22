param(
    [string]$Source = (Join-Path $PSScriptRoot '..\.tools\analyzer-0410'),
    [int]$Jobs = 6,
    [string]$Repository = $env:BSL_ANALYZER_REPOSITORY
)
$ErrorActionPreference = 'Stop'
$version = '0.4.10'
$revision = 'e30d061e0f14480c19970e267e36fe38772d58fb'
if (-not (Test-Path -LiteralPath $Source)) {
    if ([string]::IsNullOrWhiteSpace($Repository)) {
        throw "Provide a local BSL Analyzer $version checkout via -Source or set -Repository."
    }
    git clone --depth 1 --branch "v$version" -- $Repository $Source
    if ($LASTEXITCODE) { throw 'Cannot download BSL Analyzer' }
}
if ((git -C $Source rev-parse HEAD) -ne $revision) { throw 'Wrong BSL Analyzer revision' }

# crates/* is already a workspace member. Keep the upstream dependency lock
# and add only the local adapter package in this dedicated build checkout.
$crate = Join-Path $Source 'crates\better-tools-bsl'
New-Item -ItemType Directory -Path $crate -Force | Out-Null
foreach ($file in 'Cargo.toml','lib.rs') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $crate
}
$tools = Join-Path $env:LOCALAPPDATA 'BetterTools\build-bsl-0410'
$oldPath = $env:Path
$oldCargoHome = $env:CARGO_HOME
try {
    $target = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { Join-Path $Source 'target' }
    if (-not (Get-Command cargo -ErrorAction SilentlyContinue) -and (Test-Path "$tools\rust\bin\cargo.exe")) {
        $env:Path = "$tools\rust\bin;$tools\mingw64\bin;$oldPath"
        $env:CARGO_HOME = Join-Path $tools 'cargo'
        $target = Join-Path $tools 'target'
    }
    $link = @()
    if (rustc -vV | Select-String '^host: .*windows-gnu$') {
        # Electron runs outside the compiler environment. Prefer the static C++
        # runtime for native dependencies so no MinGW DLLs are needed at launch.
        $libs = Join-Path $target 'static-cxx'
        New-Item -ItemType Directory -Path $libs -Force | Out-Null
        foreach ($lib in 'libstdc++.a','libwinpthread.a') {
            Copy-Item -LiteralPath (g++.exe "-print-file-name=$lib") -Destination $libs
        }
        $link = @('-L', "native=$libs", '-C', 'link-arg=-lwinpthread')
    }
    cargo rustc --manifest-path (Join-Path $crate 'Cargo.toml') --target-dir $target --release --lib --jobs $Jobs `
        --config 'profile.release.lto=false' --config 'profile.release.codegen-units=16' --config 'profile.release.opt-level=2' -- @link
    if ($LASTEXITCODE) { throw 'Cannot build the Rust BSL module' }
} finally {
    $env:Path = $oldPath
    $env:CARGO_HOME = $oldCargoHome
}
$install = Join-Path $env:LOCALAPPDATA "BetterTools\bsl-analyzer\v$version"
New-Item -ItemType Directory -Path $install -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $Source 'LICENSE-MIT') -Destination $install
Copy-Item -LiteralPath (Join-Path $target 'release\better_tools_bsl.dll') -Destination (Join-Path $install 'better-tools-bsl.node')
