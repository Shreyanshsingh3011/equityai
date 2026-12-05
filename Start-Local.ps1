param([string]$PythonExecutable = '')
$ErrorActionPreference = 'Stop'
$ProjectRoot = $PSScriptRoot
if (-not $PythonExecutable) {
    $PythonExecutable = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $PythonExecutable)) {
        $PythonExecutable = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
    }
}
if (-not (Test-Path -LiteralPath $PythonExecutable)) {
    throw 'Create the .venv described in README.md, or pass -PythonExecutable with an installed Python 3.12+ path.'
}
$TaskRoot = Split-Path (Split-Path $ProjectRoot -Parent) -Parent
$ScratchDependencies = Join-Path $TaskRoot 'work\python-deps'
$SearchPaths = @((Join-Path $ProjectRoot 'apps\api'))
if (Test-Path -LiteralPath $ScratchDependencies) { $SearchPaths += $ScratchDependencies }
if ($env:PYTHONPATH) { $SearchPaths += $env:PYTHONPATH }
$env:PYTHONPATH = $SearchPaths -join [IO.Path]::PathSeparator
& $PythonExecutable (Join-Path $ProjectRoot 'scripts\dev.py')
