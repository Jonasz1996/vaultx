# VaultX installer for Windows, with Docker Desktop. In PowerShell:
#
#   irm https://docs.jbogaert.be/vaultx/install.ps1 | iex
#
# Run the same command again to update: it fetches the newest compose.yaml and images and keeps
# your .env. What it does, in order:
#   1. checks the CPU (64-bit x86 or ARM), the memory and the free disk space;
#   2. offers to install Docker Desktop with winget when it is missing;
#   3. stops with a clear message when Docker is not running;
#   4. downloads compose.yaml from the VaultX repository (branch main) to %USERPROFILE%\vaultx;
#   5. creates .env there with random secrets, unless it already exists;
#   6. runs "docker compose pull" and "docker compose up -d" and opens VaultX in the browser.
#
# Optional settings (environment variables, e.g. $env:VAULTX_HTTP_PORT = "8081"):
#   VAULTX_DIR, VAULTX_HTTP_PORT, VAULTX_SKIP_CHECKS=1, VAULTX_REPO, VAULTX_BRANCH,
#   VAULTX_COMPOSE_URL, VAULTX_IMAGE, VAULTX_VERSION (see docs/install.md).
#
# Works in Windows PowerShell 5.1 and PowerShell 7. Everything runs inside one script block, so a
# download that breaks off halfway does nothing, nothing is left behind in your PowerShell session,
# and an error never closes the window.

& {
    function Install-VaultX {
        [CmdletBinding()]
        param()

        # Minimum and recommended requirements. README.md and docs/install.md show the same values.
        # Docker Desktop itself needs 4 GB of memory, so Windows needs more than Linux.
        $MinCpus = 1
        $RecCpus = 2
        $MinRamGB = 4
        $RecRamGB = 8
        $MinDiskMB = 2048
        $RecDiskMB = 10240

        $DocsUrl = 'https://docs.jbogaert.be/vaultx/'
        # The progress bar of Invoke-WebRequest makes downloads very slow in Windows PowerShell 5.1.
        $ProgressPreference = 'SilentlyContinue'
        $Repo = Get-Setting 'VAULTX_REPO' 'jbogaert-labs/vaultx'
        $Branch = Get-Setting 'VAULTX_BRANCH' 'main'
        $ComposeUrl = Get-Setting 'VAULTX_COMPOSE_URL' "https://raw.githubusercontent.com/$Repo/$Branch/compose.yaml"
        $Dir = Get-Setting 'VAULTX_DIR' (Join-Path $env:USERPROFILE 'vaultx')

        # Older Windows PowerShell does not offer TLS 1.2 by default; GitHub needs it.
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

        # 1. Requirements
        $arch = $env:PROCESSOR_ARCHITEW6432
        if (-not $arch) { $arch = $env:PROCESSOR_ARCHITECTURE }
        if ($arch -ne 'AMD64' -and $arch -ne 'ARM64') {
            Write-Fail "This CPU ($arch) is not supported: VaultX images exist for 64-bit x86 (amd64) and ARM (arm64)."
            return
        }
        $cpus = [Environment]::ProcessorCount
        $ramGB = [Math]::Round((Get-CimInstance -ClassName Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
        $root = [IO.Path]::GetPathRoot($Dir)
        $diskMB = [Math]::Floor((New-Object IO.DriveInfo $root).AvailableFreeSpace / 1MB)
        Write-Step "This computer: $arch, $cpus CPU core(s), $ramGB GB memory, $diskMB MB free on $root"

        $problems = @()
        if ($cpus -lt $MinCpus) { $problems += "at least $MinCpus CPU core is needed" }
        # Windows reports a bit less than the installed memory: allow 10 percent.
        if ($ramGB -lt ($MinRamGB * 0.9)) { $problems += "at least $MinRamGB GB memory is needed (found $ramGB GB)" }
        if ($diskMB -lt $MinDiskMB) { $problems += "at least $MinDiskMB MB free disk space is needed on $root (found $diskMB MB)" }
        if ($problems.Count -gt 0) {
            foreach ($p in $problems) { Write-Host "Error: $p" -ForegroundColor Red }
            if ((Get-Setting 'VAULTX_SKIP_CHECKS' '0') -eq '1') {
                Write-Warning 'Continuing anyway (VAULTX_SKIP_CHECKS=1).'
            } else {
                Write-Fail "This computer is below the minimum requirements ($DocsUrl). Set `$env:VAULTX_SKIP_CHECKS = '1' to install anyway."
                return
            }
        }
        if ($cpus -lt $RecCpus) { Write-Warning "$RecCpus CPU cores are recommended." }
        if ($ramGB -lt ($RecRamGB * 0.9)) { Write-Warning "$RecRamGB GB memory is recommended." }
        if ($diskMB -lt $RecDiskMB) { Write-Warning "$RecDiskMB MB free disk space is recommended (attachments and backups)." }

        # 2. Docker Desktop
        if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
            Write-Step 'Docker Desktop is not installed.'
            if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
                Write-Fail 'Install Docker Desktop from https://docs.docker.com/desktop/setup/install/windows-install/, start it, and run this command again.'
                return
            }
            $answer = Read-Host 'Install Docker Desktop now with winget? [y/N]'
            if ($answer -notmatch '^(y|yes)$') {
                Write-Fail 'VaultX needs Docker Desktop. Install it (winget install -e --id Docker.DockerDesktop), start it, and run this command again.'
                return
            }
            Write-Step 'Installing Docker Desktop (winget install -e --id Docker.DockerDesktop)'
            $code = Invoke-Native 'winget' @('install', '-e', '--id', 'Docker.DockerDesktop')
            if ($code -ne 0) {
                Write-Fail "winget could not install Docker Desktop (exit code $code). Install it from https://docs.docker.com/desktop/, start it, and run this command again."
                return
            }
            Write-Host ''
            Write-Host 'Docker Desktop is installed. Start Docker Desktop (Windows may ask you to sign out or restart first),'
            Write-Host 'wait until it shows "Engine running", and run the install command again:'
            Write-Host ''
            Write-Host "  irm ${DocsUrl}install.ps1 | iex"
            return
        }

        # 3. Docker running, Compose v2
        if ((Invoke-Native 'docker' @('info') -Quiet) -ne 0) {
            Write-Fail 'Docker is installed but not running. Start Docker Desktop, wait until it shows "Engine running", and run this command again.'
            return
        }
        $composeVersion = (Get-NativeOutput 'docker' @('compose', 'version', '--short')).TrimStart('v')
        $major = 0
        if (-not [int]::TryParse(($composeVersion -split '\.')[0], [ref]$major) -or $major -lt 2) {
            Write-Fail "Docker Compose v2 or newer is needed (found '$composeVersion'). Update Docker Desktop and run this command again."
            return
        }
        Write-Step "Docker Compose $composeVersion"

        # 4. compose.yaml
        Write-Step "Downloading compose.yaml from $ComposeUrl"
        New-Item -ItemType Directory -Force -Path $Dir | Out-Null
        $tmp = Join-Path $Dir 'compose.yaml.download'
        try {
            Invoke-WebRequest -UseBasicParsing -Uri $ComposeUrl -OutFile $tmp
        } catch {
            Write-Fail "Could not download ${ComposeUrl}: $($_.Exception.Message)"
            return
        }
        if (-not (Select-String -Path $tmp -Pattern '^services:' -Quiet)) {
            Remove-Item -Force $tmp
            Write-Fail "$ComposeUrl is not a compose file."
            return
        }
        Move-Item -Force $tmp (Join-Path $Dir 'compose.yaml')

        # 5. .env, never overwritten
        $envFile = Join-Path $Dir '.env'
        $newInstall = -not (Test-Path $envFile)
        if ($newInstall) {
            $port = Get-Setting 'VAULTX_HTTP_PORT' '8080'
            if (Get-Command Get-NetTCPConnection -ErrorAction SilentlyContinue) {
                if (Get-NetTCPConnection -LocalPort ([int]$port) -State Listen -ErrorAction SilentlyContinue) {
                    Write-Fail "Port $port is already in use. Choose another one and run the command again: `$env:VAULTX_HTTP_PORT = '8081'; irm ${DocsUrl}install.ps1 | iex"
                    return
                }
            }
            $url = "http://localhost:$port"
            $date = (Get-Date).ToUniversalTime().ToString('yyyy-MM-dd')
            $lines = @(
                "# VaultX settings, created by install.ps1 on $date.",
                '# Keep this file private and back it up: without VAULTX_SECRET_KEY the stored settings of the',
                '# integrations cannot be decrypted. install.ps1 never overwrites it; after a change, run',
                '# "docker compose up -d" in this folder (or the install command again).',
                "VAULTX_IMAGE=$(Get-Setting 'VAULTX_IMAGE' 'ghcr.io/jbogaert-labs/vaultx')",
                '# "latest" follows each new release when you run the install command again; or pin one, e.g. v0.9.0.',
                "VAULTX_VERSION=$(Get-Setting 'VAULTX_VERSION' 'latest')",
                "VAULTX_HTTP_PORT=$port",
                "VAULTX_PUBLIC_URL=$url",
                "POSTGRES_PASSWORD=$(New-Secret 24)",
                "VAULTX_SECRET_KEY=$(New-Secret 32)",
                '# Plain http on this computer. The Bitwarden apps on other devices and passkeys need HTTPS:',
                '# put VaultX behind a reverse proxy, set VAULTX_PUBLIC_URL to the https address and this to true.',
                'VAULTX_COOKIE_SECURE=false',
                '# Language of the web interface for people who did not choose one (en, nl).',
                'VAULTX_DEFAULT_LOCALE=en'
            )
            # UTF-8 without BOM and with LF line ends, as Docker Compose expects.
            [IO.File]::WriteAllText($envFile, (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding $false))
            Protect-File $envFile
            Write-Step "Created $envFile with random secrets. Back it up."
        } else {
            Write-Step "Keeping the existing $envFile"
        }
        $port = Get-EnvValue $envFile 'VAULTX_HTTP_PORT' '8080'
        $url = Get-EnvValue $envFile 'VAULTX_PUBLIC_URL' "http://localhost:$port"

        # 6. Pull and start
        Push-Location $Dir
        try {
            Write-Step 'Downloading the images'
            if ((Invoke-Native 'docker' @('compose', 'pull')) -ne 0) {
                Write-Fail "Could not download the images. Check the network, and that VAULTX_IMAGE and VAULTX_VERSION in $envFile exist."
                return
            }
            Write-Step 'Starting VaultX (database, migrations, backend, web interface)'
            if ((Invoke-Native 'docker' @('compose', 'up', '-d', '--remove-orphans')) -ne 0) {
                Write-Fail "VaultX did not start. Look at the logs: cd `"$Dir`"; docker compose logs"
                return
            }
        } finally {
            Pop-Location
        }

        $up = $false
        for ($i = 0; $i -lt 60 -and -not $up; $i++) {
            try {
                $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$port/health" -TimeoutSec 3
                $up = ($r.StatusCode -eq 200)
            } catch {
                Start-Sleep -Seconds 2
            }
        }
        if ($up) {
            Write-Step 'VaultX is running.'
        } else {
            Write-Warning "VaultX did not answer on port $port within 2 minutes. Look at the logs: cd `"$Dir`"; docker compose logs"
        }

        Write-Host ''
        Write-Host "  Open VaultX:    $url"
        Write-Host "  Documentation:  $DocsUrl"
        Write-Host "  Files:          $Dir (compose.yaml, .env)"
        if ($newInstall) {
            Write-Host ''
            Write-Host 'Create the first (admin) account; it asks for the password:'
            Write-Host ''
            Write-Host "  cd `"$Dir`"; docker compose exec backend python -m app.cli create-user --username admin --email you@example.com --admin"
        }
        Write-Host ''
        Write-Host 'To update later, run the same install command again.'
        if ($up) {
            try { Start-Process $url } catch { Write-Host "Open $url in your browser." }
        }
    }

    function Get-Setting([string]$Name, [string]$Default) {
        $value = [Environment]::GetEnvironmentVariable($Name)
        if ([string]::IsNullOrEmpty($value)) { return $Default }
        return $value
    }

    function Write-Step([string]$Text) {
        Write-Host "==> $Text" -ForegroundColor Cyan
    }

    function Write-Fail([string]$Text) {
        Write-Host "Error: $Text" -ForegroundColor Red
    }

    # Run a program and return its exit code. Output goes to the screen (or nowhere with -Quiet);
    # error output of the program never stops the script, also not in Windows PowerShell 5.1.
    function Invoke-Native([string]$File, [string[]]$Arguments, [switch]$Quiet) {
        $previous = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            if ($Quiet) {
                & $File @Arguments *> $null
            } else {
                & $File @Arguments | Out-Host
            }
            return $LASTEXITCODE
        } catch {
            return 1
        } finally {
            $ErrorActionPreference = $previous
        }
    }

    # Run a program and return its output as one string ('' when it fails).
    function Get-NativeOutput([string]$File, [string[]]$Arguments) {
        $previous = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $out = & $File @Arguments 2> $null
            if ($LASTEXITCODE -ne 0) { return '' }
            return (($out | Out-String).Trim())
        } catch {
            return ''
        } finally {
            $ErrorActionPreference = $previous
        }
    }

    # Hex string from the system's cryptographic random generator.
    function New-Secret([int]$Bytes) {
        $buffer = New-Object byte[] $Bytes
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try {
            $rng.GetBytes($buffer)
        } finally {
            $rng.Dispose()
        }
        return (($buffer | ForEach-Object { $_.ToString('x2') }) -join '')
    }

    # Only the current user may read the file (like chmod 600). Best effort.
    function Protect-File([string]$Path) {
        try {
            $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
            & icacls $Path /inheritance:r /grant:r "${user}:(R,W)" *> $null
            if ($LASTEXITCODE -ne 0) { Write-Warning "Could not limit access to $Path to $user only." }
        } catch {
            Write-Warning "Could not limit access to $Path to your account only."
        }
    }

    # Value of a key in the .env file (the last one wins), or the default.
    function Get-EnvValue([string]$Path, [string]$Key, [string]$Default) {
        $value = $Default
        foreach ($line in [IO.File]::ReadAllLines($Path)) {
            if ($line.StartsWith("$Key=")) { $value = $line.Substring($Key.Length + 1) }
        }
        return $value
    }

    Install-VaultX
}
