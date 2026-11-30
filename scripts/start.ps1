param([string]$PythonExecutable)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not $PythonExecutable) {
    foreach ($relative in @('.venv-replay\Scripts\python.exe', '.venv\Scripts\python.exe')) {
        $candidate = Join-Path -Path $projectRoot -ChildPath $relative
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            $PythonExecutable = $candidate
            break
        }
    }
}
if (-not $PythonExecutable -or -not (Test-Path -LiteralPath $PythonExecutable -PathType Leaf)) {
    throw '未找到 Python 虚拟环境。请按 README.md 创建 .venv-replay 并安装 requirements-replay.txt。'
}
Push-Location -LiteralPath $projectRoot
try {
    & $PythonExecutable -m streamlit run app/app.py --server.address 127.0.0.1
    if ($LASTEXITCODE -ne 0) {
        throw "Streamlit 退出，退出码：$LASTEXITCODE"
    }
} finally {
    Pop-Location
}
