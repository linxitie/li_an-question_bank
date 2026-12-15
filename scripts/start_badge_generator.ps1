# start_badge_generator.ps1
# 启动徽章生成器（伪3D 渲染工作台）后端，默认监听 9000（可 -Port 覆盖）。
# 首次运行自动为 badge-generator/server 安装依赖；要求 Node >= 22.5。

param([int]$Port = 9000)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot          # 仓库根（本脚本位于 scripts/ 下）
$serverDir = Join-Path $root "badge-generator\server"

if (-not (Test-Path (Join-Path $serverDir "node_modules"))) {
    Write-Host "首次运行：安装 server 依赖（npm install）..."
    Push-Location $serverDir
    try {
        npm install
        if ($LASTEXITCODE -ne 0) { throw "npm install 失败（请确认已装 Node >= 22.5）" }
    }
    finally {
        Pop-Location
    }
}

Write-Host "启动徽章生成器 -> http://127.0.0.1:$Port （Ctrl+C 停止）"
Push-Location $serverDir
$env:PORT = "$Port"
try {
    node --no-warnings server.js
}
finally {
    Pop-Location
}