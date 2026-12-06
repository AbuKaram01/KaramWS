# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# install-windows.ps1 - one-command installer for KaramWS on Windows 10/11 (64-bit), run from a checkout as your
# normal user. Everything goes into your own profile: no administrator rights are needed.

<#
.SYNOPSIS
    Installs KaramWS and everything it needs on Windows 10/11 (64-bit).
.DESCRIPTION
    Sets up, in this order:
      1. The GTK 4 + libadwaita runtime: the copy inside the installer, else the prebuilt gvsbuild release, unless
         -GtkDir points at your own.
      2. Python itself when it is missing: the python.org installer inside the KaramWS installer, else winget.
      3. A Python virtual environment in .venv that matches the PyGObject wheel shipped with that runtime.
      4. KaramWS and its Python dependencies (trafilatura, httpx, Playwright ...): the wheels inside the KaramWS
         installer, else downloaded.
      5. Chromium, the browser Playwright drives for pages that need JavaScript: the copy inside the KaramWS
         installer, else downloaded.
      6. A Start menu entry.
.PARAMETER GtkDir
    Use an existing GTK 4 runtime folder (one that contains bin, lib and share) instead of the copy inside the
    installer or a download.
.PARAMETER GtkTag
    The gvsbuild release to download the GTK runtime from (a tag such as 2026.8.0, or "latest"). By default the
    release this project is tested with (see scripts\gtk-portable.ps1): the newest one may carry wheels for a Python
    version that the other libraries do not support yet.
.PARAMETER PythonVersion
    Force a Python version, e.g. 3.13. By default it follows the PyGObject wheel of the GTK runtime.
.PARAMETER SkipBrowser
    Do not download Chromium when the installer did not carry it (pages that need JavaScript then cannot be read;
    the automated tests use this).
.PARAMETER NoShortcut
    Do not create the Start menu entry.
.PARAMETER LogFile
    Also write everything this script prints to this file (the installer does, so that a failure can be looked at).
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1 -SkipBrowser
#>
[CmdletBinding()]
param(
    [string]$GtkDir = "",
    [string]$GtkTag = "",
    [string]$PythonVersion = "",
    [switch]$SkipBrowser,
    [switch]$NoShortcut,
    [string]$LogFile = ""
)

Set-StrictMode -Version 2.0

# This script is for Windows only; say so clearly instead of failing on a missing %LOCALAPPDATA%.
if ($env:OS -ne 'Windows_NT') {
    Write-Host ('ERR This script is for Windows. On Linux use scripts/install-debian.sh or ' +
                'scripts/install-arch.sh.') -ForegroundColor Red
    exit 1
}
$ErrorActionPreference = 'Stop'
# Makes Invoke-WebRequest much faster in Windows PowerShell 5.1.
$ProgressPreference = 'SilentlyContinue'
if ($LogFile) {
    try {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $LogFile) | Out-Null
        Start-Transcript -Path $LogFile -Force | Out-Null
    } catch {
        Write-Host "!!  The log file $LogFile could not be opened: $($_.Exception.Message)" -ForegroundColor Yellow
    }
}
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }

$AppId         = 'io.github.AbuKaram01.KaramWS'
$MinPython     = [version]'3.10'
$ProjectRoot   = Split-Path -Parent $PSScriptRoot
$DataRoot      = Join-Path $env:LOCALAPPDATA 'karamws'
$DefaultGtk    = Join-Path $DataRoot 'gtk'
$Venv          = Join-Path $ProjectRoot '.venv'

function Info($Text) { Write-Host "==> $Text" -ForegroundColor Cyan }
function Ok($Text)   { Write-Host "OK  $Text" -ForegroundColor Green }
function Warn($Text) { Write-Host "!!  $Text" -ForegroundColor Yellow }
function Fail($Text) { Write-Host "ERR $Text" -ForegroundColor Red; exit 1 }

# Runs a native command and returns its output; $null when it failed. Never throws.
function Run-Quietly([string]$Exe, [string[]]$Arguments) {
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & $Exe @Arguments 2>$null
        if ($LASTEXITCODE -ne 0) { return $null }
        return $output
    } catch { return $null } finally { $ErrorActionPreference = $saved }
}

if (-not [Environment]::Is64BitOperatingSystem) { Fail 'KaramWS needs 64-bit Windows.' }
if (-not (Test-Path (Join-Path $ProjectRoot 'pyproject.toml'))) {
    Fail "pyproject.toml not found in $ProjectRoot. Run this script from a checkout."
}

# The helper scripts are dot-sourced, so that their functions are available below:
#   gtk-portable.ps1         Test-GtkRuntime, Resolve-GtkChoice, Get-PortableGtk
#   python-bundle.ps1        Find-PythonInstaller, Install-PythonFromInstaller, Test-Wheelhouse
#   browsers-portable.ps1    Test-BrowsersFolder
. (Join-Path $PSScriptRoot 'gtk-portable.ps1')
. (Join-Path $PSScriptRoot 'python-bundle.ps1')
. (Join-Path $PSScriptRoot 'browsers-portable.ps1')

# --- 1. The GTK 4 + libadwaita runtime -------------------------------------------------------------------------

# -GtkDir wins; then the runtime inside the installer (<application folder>\gtk, which the application finds by itself,
# so nothing has to be saved for it); then the default folder, where one is downloaded when it is missing.
$gtkExplicit = [bool]$GtkDir
$gtkChoice   = Resolve-GtkChoice -Explicit $GtkDir -ProjectRoot $ProjectRoot -DefaultDir $DefaultGtk
$GtkDir      = $gtkChoice.Dir
$CustomGtk   = $gtkChoice.Custom
if (-not $gtkExplicit -and -not $gtkChoice.Bundled -and (Test-Path (Join-Path $ProjectRoot 'gtk'))) {
    Warn "The GTK runtime inside the installer ($(Join-Path $ProjectRoot 'gtk')) is incomplete; using another one."
}

if (Test-GtkRuntime $GtkDir) {
    if ($gtkChoice.Bundled) { Ok "GTK 4 and libadwaita come with the installer ($GtkDir)" }
    else { Ok "GTK 4 and libadwaita found in $GtkDir" }
} else {
    if ($CustomGtk) {
        Fail ("$GtkDir is not a complete GTK 4 runtime " +
              '(it needs bin, the Gtk-4.0 and Adw-1 typelibs, and adwaita-1-*.dll).')
    }
    Warn 'The prebuilt gvsbuild binaries are provided as-is and are not security-updated by their authors;'
    Warn 'for a machine you care about, build your own (see the README) and pass -GtkDir.'
    if (-not (Get-PortableGtk -Target $GtkDir -Tag $GtkTag)) {
        Fail ("Could not get the gvsbuild GTK 4 runtime. Download GTK4_Gvsbuild_<release>_x64.zip from " +
              "https://github.com/wingtk/gvsbuild/releases yourself, unzip it, and pass the folder as -GtkDir.")
    }
    if (-not (Test-GtkRuntime $GtkDir)) {
        Fail ("The downloaded GTK runtime does not contain libadwaita. Build it yourself with:`n" +
              ("    gvsbuild build --enable-gi --py-wheel gtk4 libadwaita librsvg adwaita-icon-theme " +
               "pygobject pycairo`n") +
              "and pass the output folder (C:\gtk-build\gtk\x64\release) as -GtkDir.")
    }
    Ok "GTK 4 and libadwaita installed in $GtkDir"
}

# --- 2. Python: the version has to match the PyGObject wheel of the runtime -----------------------------------

# The Python version ("3.14") a PyGObject or pycairo wheel is for, or $null.
function Get-WheelVersion([string]$FileName) {
    if ($FileName -match '-cp(\d)(\d+)-cp\d+-win_amd64\.whl$') {
        return [version]("{0}.{1}" -f $Matches[1], $Matches[2])
    }
    return $null
}

# The python.exe of version <x.y> that is on this machine: in the usual folders, else the py launcher's, else the one on
# PATH. $null when there is none.

function Find-Python([string]$Version) {
    $tag = $Version.Replace('.', '')
    $direct = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python$tag\python.exe"),
        "C:\Program Files\Python$tag\python.exe"
    )
    foreach ($path in $direct) { if (Test-Path $path) { return $path } }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $found = Run-Quietly 'py' @("-$Version-64", '-c', 'import sys; print(sys.executable)')
        if ($found) { return ([string]$found).Trim() }
    }
    # A Python that the launcher does not know (conda, scoop, a CI image). The Microsoft Store stub is not one.
    $onPath = Get-Command python -ErrorAction SilentlyContinue
    if ($onPath -and $onPath.Source -notlike '*\WindowsApps\*') {
        $reported = Run-Quietly $onPath.Source @('-c', $script:PythonMinorSnippet)
        if ($reported -and ([string]$reported).Trim() -eq $Version) { return $onPath.Source }
    }
    return $null
}

# The python.org installer that came inside the KaramWS installer (<application folder>\python) comes first: it needs no
# internet and no winget. Without it, or when it does not finish, winget installs Python.
function Install-Python([string]$Version) {
    $bundled = Find-PythonInstaller (Join-Path $ProjectRoot 'python') $Version
    if ($bundled) {
        Info "Installing Python $Version from the installer that came with KaramWS (nothing is downloaded)..."
        New-Item -ItemType Directory -Force -Path $DataRoot | Out-Null
        $pythonLog = Join-Path $DataRoot 'python-install.log'
        if (Install-PythonFromInstaller $bundled $pythonLog) { return }
        Warn "The Python installer that came with KaramWS did not finish (its log is $pythonLog)."
    }
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Fail ("Python $Version is needed and winget is not available. Install Python $Version from " +
              "https://www.python.org/downloads/ and run this script again.")
    }
    Info "Installing Python $Version with winget..."
    & winget install --id "Python.Python.$Version" --exact --scope user --silent `
        --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { Warn "winget reported exit code $LASTEXITCODE." }
}

$wheelDir = Join-Path $GtkDir 'wheels'
$gobjectWheels = @(Get-ChildItem $wheelDir -Filter 'pygobject*.whl' -ErrorAction SilentlyContinue)
$cairoWheels   = @(Get-ChildItem $wheelDir -Filter 'pycairo*.whl' -ErrorAction SilentlyContinue)
if ($gobjectWheels.Count -eq 0 -or $cairoWheels.Count -eq 0) {
    Fail ("No PyGObject/pycairo wheels in $wheelDir. " +
          "Build them with gvsbuild (--py-wheel) and copy them into that folder.")
}

$versions = @($gobjectWheels |
    ForEach-Object { Get-WheelVersion $_.Name } |
    Where-Object { $_ -and $_ -ge $MinPython } |
    Sort-Object -Descending -Unique)
if ($PythonVersion) { $versions = @($versions | Where-Object { "$($_.Major).$($_.Minor)" -eq $PythonVersion }) }
if ($versions.Count -eq 0) {
    $available = @($gobjectWheels |
        ForEach-Object { Get-WheelVersion $_.Name } |
        Where-Object { $_ } |
        Sort-Object -Unique |
        ForEach-Object { "$($_.Major).$($_.Minor)" })
    $wanted = if ($PythonVersion) { "Python $PythonVersion" } else { "Python $MinPython or newer, which KaramWS needs" }
    Fail ("The PyGObject wheels in $wheelDir are for Python $($available -join ', '), not for $wanted.`n" +
          "They come from a gvsbuild release; use one whose wheels are for the Python you want (-GtkTag), " +
          "or pass -GtkDir.")
}

$python = $null
$chosen = $null
foreach ($candidate in $versions) {
    $text = "$($candidate.Major).$($candidate.Minor)"
    $found = Find-Python $text
    if ($found) { $python = $found; $chosen = $text; break }
}
if (-not $python) {
    $chosen = "$($versions[0].Major).$($versions[0].Minor)"
    Install-Python $chosen
    $python = Find-Python $chosen
    if (-not $python) {
        Fail ("Python $chosen was installed but could not be found. " +
              "Open a new PowerShell window and run this script again.")
    }
}
Ok "Using Python $chosen ($python)"

# --- 3. The virtual environment --------------------------------------------------------------------------------

$venvPython  = Join-Path $Venv 'Scripts\python.exe'
$venvPythonW = Join-Path $Venv 'Scripts\pythonw.exe'
if (Test-Path $venvPython) {
    $existing = Run-Quietly $venvPython @('-c', $script:PythonMinorSnippet)
    if (-not $existing -or ([string]$existing).Trim() -ne $chosen) {
        Info 'The existing .venv was made with another Python version; recreating it...'
        Remove-Item $Venv -Recurse -Force
    }
}
if (-not (Test-Path $venvPython)) {
    Info 'Creating the virtual environment (.venv)...'
    & $python -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Fail 'Could not create the virtual environment.' }
}

function Pip([string[]]$Arguments) {
    & $venvPython -m pip @Arguments
    if ($LASTEXITCODE -ne 0) { throw "pip $($Arguments -join ' ') failed (exit code $LASTEXITCODE)." }
}
function Try-Pip([string[]]$Arguments) {
    # What pip prints must not become part of the result.
    & $venvPython -m pip @Arguments | Out-Host
    return ($LASTEXITCODE -eq 0)
}

# The Python libraries inside the KaramWS installer, when they are for this Python: nothing is downloaded for them.
$wheelhouse = Join-Path $ProjectRoot 'wheelhouse'
$offline = Test-Wheelhouse $wheelhouse $chosen
if ($offline) { Ok "The Python libraries come with the installer ($wheelhouse)" }
elseif (Test-Path $wheelhouse) {
    $why = Get-WheelhouseProblem $wheelhouse $chosen
    Warn "The libraries inside the installer ($wheelhouse) cannot be used ($why); downloading them instead."
}

if (-not $offline) { Pip @('install', '--upgrade', 'pip', '--quiet') }

Info 'Installing PyGObject and pycairo (the gvsbuild wheels that match the GTK runtime)...'
$wheelTag = "-cp$($chosen.Replace('.', ''))-"
$gobject = $gobjectWheels | Where-Object { $_.Name -like "*$wheelTag*" } | Select-Object -First 1
$cairo   = $cairoWheels   | Where-Object { $_.Name -like "*$wheelTag*" } | Select-Object -First 1
if (-not $gobject -or -not $cairo) { Fail "The runtime has no PyGObject and pycairo wheels for Python $chosen." }
Pip @('install', '--force-reinstall', '--quiet', $cairo.FullName, $gobject.FullName)

# --- 4. KaramWS itself -----------------------------------------------------------------------------------------

Info 'Installing KaramWS and its Python dependencies...'
$installed = $false
if ($offline) {
    $installed = Try-Pip @('install', '--quiet', '--no-index', '--find-links', $wheelhouse, '-e', $ProjectRoot)
    if ($installed) { Ok 'Python libraries installed from the wheelhouse (no internet needed).' }
    else { Warn 'The libraries could not be installed from the wheelhouse; downloading them instead.' }
}
# A library's newest release is sometimes on PyPI before its wheels for the newest Python: lxml 6.2.1 came out
# without any for Python 3.14 on Windows, so pip tried to build it from source, which needs a compiler and the C
# libraries that a user does not have. --prefer-binary takes the newest release that has a wheel instead.
if (-not $installed) { Pip @('install', '--quiet', '--prefer-binary', '-e', $ProjectRoot) }
Ok 'Python dependencies installed.'

# --- 5. The browser for JavaScript pages (Chromium) ------------------------------------------------------------

# Chromium lives in <application folder>\browsers, beside .venv: the program looks there by itself
# (src\karamws\core\paths.py), so nothing has to be saved for it. The installer carries a copy; when it does not,
# Playwright downloads one now.
$browsers = Join-Path $ProjectRoot 'browsers'
if (Test-BrowsersFolder $browsers) {
    Ok "Chromium comes with the installer ($browsers)"
} elseif ($SkipBrowser) {
    Warn 'Skipping Chromium (-SkipBrowser). KaramWS cannot read pages that need JavaScript without it.'
} else {
    Info 'Downloading Chromium, the browser for pages that need JavaScript (about 150 MB)...'
    $env:PLAYWRIGHT_BROWSERS_PATH = $browsers
    # Windows PowerShell 5.1 turns native stderr into errors under 'Stop'; Playwright prints its progress there.
    $ErrorActionPreference = 'Continue'
    try { & $venvPython -m playwright install chromium; $downloadExit = $LASTEXITCODE }
    finally { $ErrorActionPreference = 'Stop'; Remove-Item Env:\PLAYWRIGHT_BROWSERS_PATH -ErrorAction SilentlyContinue }
    if ($downloadExit -eq 0 -and (Test-BrowsersFolder $browsers)) {
        Ok 'Chromium downloaded.'
    } else {
        Warn ('Chromium could not be downloaded. KaramWS works without it, except for pages that need JavaScript. ' +
              "Try again later with:`n  `$env:PLAYWRIGHT_BROWSERS_PATH='$browsers'; & '$venvPython' -m playwright install chromium")
    }
}

# --- 6. Check that the toolkit really loads --------------------------------------------------------------------

Info 'Checking that GTK 4 and libadwaita load...'
$env:KARAMWS_GTK_DIR = $GtkDir
$probe = "import karamws.gui, gi; gi.require_version('Gtk','4.0'); gi.require_version('Adw','1'); " +
         "from gi.repository import Gtk, Adw; " +
         "print('GTK %d.%d, libadwaita %d.%d' % (Gtk.get_major_version(), Gtk.get_minor_version(), " +
         "Adw.get_major_version(), Adw.get_minor_version()))"
# Windows PowerShell 5.1 turns native stderr into errors under 'Stop'.
$ErrorActionPreference = 'Continue'
$probeOutput = & $venvPython -c $probe 2>&1
$probeExit = $LASTEXITCODE
$ErrorActionPreference = 'Stop'
if ($probeExit -ne 0) { Fail "GTK could not be loaded:`n$($probeOutput -join "`n")" }
Ok ([string]($probeOutput | Select-Object -Last 1))

# A runtime in a non-default folder has to be told to the application.
if ($CustomGtk) {
    [Environment]::SetEnvironmentVariable('KARAMWS_GTK_DIR', $GtkDir, 'User')
    Ok 'Saved KARAMWS_GTK_DIR for your user account.'
}

# --- 7. Start menu entry ---------------------------------------------------------------------------------------

if (-not $NoShortcut) {
    Info 'Creating the Start menu entry...'
    $programs = [Environment]::GetFolderPath('Programs')
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $programs 'KaramWS.lnk'))
    $shortcut.TargetPath       = $venvPythonW
    $shortcut.Arguments        = '-m karamws.gui'
    $shortcut.WorkingDirectory = $ProjectRoot
    $shortcut.Description      = ('Save web articles and Telegram channels on your own computer')
    $icon = Join-Path $ProjectRoot 'data\windows\karamws.ico'
    if (Test-Path $icon) { $shortcut.IconLocation = "$icon,0" }
    $shortcut.Save()
    Ok 'Start menu entry created: KaramWS.'
}

Write-Host ''
Ok 'KaramWS is installed.'
Write-Host ''
Write-Host '  Start it from the Start menu (KaramWS), or run:'
Write-Host "    $venvPythonW -m karamws.gui"
Write-Host '  If it does not open, run it with python.exe instead of pythonw.exe to see the error:'
Write-Host "    $venvPython -m karamws.gui"
Write-Host ''
Write-Host 'First launch: a short welcome guide opens. Then, in the Articles tab, add the links of the articles one by one (Add) and'
Write-Host 'press Start. The articles are saved as Markdown files in Documents\Articles (the folder can be changed).'
