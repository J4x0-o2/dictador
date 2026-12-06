# Dictador installer.
# Usage: irm https://raw.githubusercontent.com/J4x0-o2/dictador/main/install.ps1 | iex
# Optional env vars:
#   DICTADOR_MODEL    skip the model prompt (base, small, medium, large-v3-turbo)
#   DICTADOR_VERSION  release to install, e.g. 2.0.0 (default: latest release)
#   DICTADOR_REF      install the app code from this branch instead of the release tag (development)

function Install-Dictador {
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"  # Invoke-WebRequest is much faster without it

    $repo = "J4x0-o2/dictador"
    $installDir = Join-Path $env:LOCALAPPDATA "Dictador"
    $binDir = Join-Path $installDir "bin"
    $modelsDir = Join-Path $installDir "models"
    $venv = Join-Path $installDir ".venv"
    $python = Join-Path $venv "Scripts\python.exe"
    $pythonw = Join-Path $venv "Scripts\pythonw.exe"
    $modelBaseUrl = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main"
    $vadModel = "ggml-silero-v5.1.2.bin"
    $vadUrl = "https://huggingface.co/ggml-org/whisper-vad/resolve/main/$vadModel"

    $models = @(
        @{ Name = "base";           Info = "~150 MB  - rápido, menos preciso" },
        @{ Name = "small";          Info = "~490 MB  - equilibrado (recomendado)" },
        @{ Name = "medium";         Info = "~1.5 GB  - más preciso, ideal con GPU" },
        @{ Name = "large-v3-turbo"; Info = "~1.6 GB  - el más preciso, ideal con GPU" }
    )
    $defaultIndex = 2

    Write-Host "`n=== Instalador de Dictador ===`n" -ForegroundColor Cyan

    if ($env:DICTADOR_VERSION) {
        $tag = "v" + $env:DICTADOR_VERSION.TrimStart("v")
    } else {
        try {
            $tag = (Invoke-RestMethod "https://api.github.com/repos/$repo/releases/latest").tag_name
        } catch {
            throw "No se encontró ninguna versión publicada de Dictador (las releases traen el motor). Probá más tarde o fijá `$env:DICTADOR_VERSION."
        }
    }
    $ref = if ($env:DICTADOR_REF) { $env:DICTADOR_REF } else { $tag }
    $sourceUrl = if ($env:DICTADOR_REF) {
        "https://github.com/$repo/archive/refs/heads/$ref.zip"
    } else {
        "https://github.com/$repo/archive/refs/tags/$tag.zip"
    }
    Write-Host "Versión: $tag$(if ($env:DICTADOR_REF) { " (código de la rama $ref)" })"

    if ($env:DICTADOR_MODEL) {
        $model = $env:DICTADOR_MODEL
    } else {
        Write-Host "¿Qué modelo de voz querés instalar?"
        for ($i = 0; $i -lt $models.Count; $i++) {
            Write-Host ("  {0}) {1,-15} {2}" -f ($i + 1), $models[$i].Name, $models[$i].Info)
        }
        $choice = Read-Host "Elegí un número [$defaultIndex]"
        if (-not $choice) { $choice = $defaultIndex }
        if ($choice -notmatch '^\d+$' -or [int]$choice -lt 1 -or [int]$choice -gt $models.Count) {
            throw "Opción inválida: $choice"
        }
        $model = $models[[int]$choice - 1].Name
    }
    Write-Host "Modelo: $model`n"

    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host "[1/6] Instalando uv (gestor de Python)..."
        Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
        $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    } else {
        Write-Host "[1/6] uv ya está instalado"
    }

    # Stop a running copy (app and its whisper-server) so its files can be replaced.
    Get-CimInstance Win32_Process -Filter "Name like 'python%' or Name = 'whisper-server.exe'" |
        Where-Object { $_.CommandLine -like "*$installDir*" -or $_.ExecutablePath -like "$installDir*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 1  # let the processes release their files

    $tmp = Join-Path $env:TEMP "dictador-$([guid]::NewGuid())"
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        Write-Host "[2/6] Descargando Dictador..."
        $zip = Join-Path $tmp "src.zip"
        Invoke-WebRequest $sourceUrl -OutFile $zip
        Expand-Archive $zip -DestinationPath (Join-Path $tmp "src")
        $src = Get-ChildItem (Join-Path $tmp "src") -Directory | Select-Object -First 1
        New-Item -ItemType Directory -Path $installDir -Force | Out-Null
        Remove-Item (Join-Path $installDir "*.py") -ErrorAction SilentlyContinue  # drop modules removed upstream
        Copy-Item (Join-Path $src.FullName "*.py") $installDir -Exclude "test_*" -Force
        Copy-Item (Join-Path $src.FullName "requirements.txt") $installDir -Force

        Write-Host "[3/6] Descargando el motor de transcripción (whisper.cpp con GPU Vulkan)..."
        $binZip = Join-Path $tmp "whisper-server.zip"
        try {
            Invoke-WebRequest "https://github.com/$repo/releases/download/$tag/whisper-server-win-x64.zip" -OutFile $binZip
        } catch {
            throw "La versión $tag no tiene el motor publicado (whisper-server-win-x64.zip). Elegí otra con `$env:DICTADOR_VERSION."
        }
        if (Test-Path $binDir) { Remove-Item $binDir -Recurse -Force }
        Expand-Archive $binZip -DestinationPath $binDir
    } finally {
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }

    Write-Host "[4/6] Instalando Python y dependencias..."
    # Recreate the venv so packages dropped from requirements.txt (e.g. faster-whisper in 1.x) go away.
    if (Test-Path $venv) { Remove-Item $venv -Recurse -Force }
    uv venv --python 3.11 $venv
    uv pip install --python $python -r (Join-Path $installDir "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "Falló la instalación de dependencias" }

    # Python reads this with utf-8-sig, but write it without BOM anyway.
    $configPath = Join-Path $installDir "config.json"
    $config = @{ model = $model; device = "auto" }
    if (Test-Path $configPath) {
        # Keep settings the user already chose (device, threads), but apply the new model.
        try {
            $old = Get-Content $configPath -Raw | ConvertFrom-Json
            foreach ($p in $old.PSObject.Properties) { if ($p.Name -ne "model") { $config[$p.Name] = $p.Value } }
        } catch {
            Write-Host "config.json anterior ilegible; se reemplaza por uno nuevo." -ForegroundColor Yellow
        }
    }
    [IO.File]::WriteAllText($configPath, ($config | ConvertTo-Json), (New-Object Text.UTF8Encoding $false))

    Write-Host "[5/6] Descargando el modelo '$model' (puede tardar varios minutos)..."
    New-Item -ItemType Directory -Path $modelsDir -Force | Out-Null
    foreach ($file in @(@{ Name = "ggml-$model.bin"; Url = "$modelBaseUrl/ggml-$model.bin" },
                        @{ Name = $vadModel; Url = $vadUrl })) {
        $target = Join-Path $modelsDir $file.Name
        if (Test-Path $target) { continue }
        Invoke-WebRequest $file.Url -OutFile "$target.part"
        Move-Item "$target.part" $target
    }
    Push-Location $installDir
    try {
        & $python -c "from icon import make_icon; make_icon('idle', 256).save('dictador.ico')"
    } finally {
        Pop-Location
    }

    Write-Host "[6/6] Creando accesos directos..."
    $shell = New-Object -ComObject WScript.Shell
    $startup = [Environment]::GetFolderPath("Startup")
    $startMenu = [Environment]::GetFolderPath("Programs")
    foreach ($dir in @($startup, $startMenu)) {
        $lnk = $shell.CreateShortcut((Join-Path $dir "Dictador.lnk"))
        $lnk.TargetPath = $pythonw
        $lnk.Arguments = "`"$(Join-Path $installDir 'dictado.py')`""
        $lnk.WorkingDirectory = $installDir
        $lnk.IconLocation = Join-Path $installDir "dictador.ico"
        $lnk.Save()
    }

    Start-Process $pythonw -ArgumentList "`"$(Join-Path $installDir 'dictado.py')`"" -WorkingDirectory $installDir

    Write-Host "`nListo. Dictador $tag está corriendo en la bandeja del sistema." -ForegroundColor Green
    Write-Host "  - Ctrl+Alt+Espacio para empezar/terminar de dictar"
    Write-Host "  - Usa tu GPU automáticamente si es compatible (AMD, Intel o NVIDIA); si no, la CPU"
    Write-Host "  - Arranca solo al iniciar Windows"
    Write-Host "  - Desinstalar: irm https://raw.githubusercontent.com/$repo/main/uninstall.ps1 | iex`n"
}

try {
    Install-Dictador
} catch {
    Write-Host "`nError: $_" -ForegroundColor Red
}
