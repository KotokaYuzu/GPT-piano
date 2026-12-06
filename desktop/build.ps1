param([string]$Preview='')
$ErrorActionPreference='Stop'
$source=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (-not $Preview) { $Preview = Join-Path $source 'frontend' }
$build=Join-Path $source 'build/desktop'
$stage=Join-Path $build 'release'
$runtime=Join-Path $stage 'desktop-runtime'
$hostDir=Join-Path $runtime 'host'
if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
New-Item -ItemType Directory -Path $runtime -Force | Out-Null
Push-Location $source
try {
    python desktop/prepare_frontend.py $Preview (Join-Path $runtime 'frontend')
    if ($LASTEXITCODE) { throw 'Frontend preparation failed.' }
    dotnet publish desktop/PianoDesktop.csproj -c Release -r win-x64 --self-contained true -o $hostDir -v quiet
    if ($LASTEXITCODE) { throw 'Desktop host publish failed.' }
    $csc=Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    & $csc /nologo /target:winexe /codepage:65001 /r:System.Windows.Forms.dll '/win32icon:desktop\app.ico' '/out:build\desktop\release\Launcher.exe' 'desktop\Launcher.cs'
    if ($LASTEXITCODE) { throw 'Desktop launcher build failed.' }
    Copy-Item -LiteralPath (Join-Path $stage 'Launcher.exe') -Destination (Join-Path $stage '钢琴演奏.exe') -Force
    Remove-Item -LiteralPath (Join-Path $stage 'Launcher.exe') -Force
    python -m PyInstaller --noconfirm --onedir --console --name PianoEngine --distpath "$build/engine-dist" --workpath "$build/pyinstaller" --specpath $build --paths $source --add-data "$source/data/songs.json;data" --add-data "$source/data/original-songs.json;data" --add-data "$source/曲谱文件编写说明.txt;." desktop_backend.py
    if ($LASTEXITCODE) { throw 'PianoEngine build failed.' }
    New-Item -ItemType Directory -Path "$runtime/soundfont" -Force | Out-Null
    Copy-Item -LiteralPath 'desktop/soundfont/SalC5Light.sf2' -Destination "$runtime/soundfont/SalC5Light.sf2" -Force
    New-Item -ItemType Directory -Path "$runtime/engine" -Force | Out-Null
    Get-ChildItem -LiteralPath "$build/engine-dist/PianoEngine" | Copy-Item -Destination "$runtime/engine" -Recurse -Force
    Copy-Item -LiteralPath '示例曲谱.json' -Destination $stage -Force
    Copy-Item -LiteralPath '曲谱文件编写说明.txt' -Destination $stage -Force
    Copy-Item -LiteralPath 'LICENSE' -Destination $stage -Force
    if (Test-Path -LiteralPath 'THIRD-PARTY-NOTICES.txt') {
        Copy-Item -LiteralPath 'THIRD-PARTY-NOTICES.txt' -Destination $stage -Force
    }
    Write-Output $stage
} finally { Pop-Location }
