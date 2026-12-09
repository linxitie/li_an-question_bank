# package_badge_generator.ps1
# 徽章生成器「干净接入包」打包脚本（白名单 git archive，不改动生成器仓库、不产生提交）
# 用法：pwsh -File package_badge_generator.ps1 [-Repo <徽章生成器路径>] [-Out <输出zip>]

param(
  [string]$Repo = "C:\Users\mumuxi\Desktop\徽章生成器-伪3D",
  [string]$Out  = "$PSScriptRoot\..\徽章生成器-接入包-clean.zip"
)
$ErrorActionPreference = "Stop"

# 白名单：仅这些顶层路径入库。
# 自动排除：plan/ scripts/ DEBUG-NOTES.md 画面约束提示词.md 图片/生成稿/ 图片/目标效果.jpg
#           server/.env（未入库） test-*.cjs .superpowers/ .dsh/ server/data/ server/.cache/（gitignore 排除）
#           svg/ 测试样例（样例/前置/首轮/对勾月桂）
$keep = @(
  "index.html", "css", "js", "vendor", "server", "materials",
  "package.json", "package-lock.json", "README.md", ".gitignore",
  "图片/素材", "图片/材质", "图片/内置示例-五角星.png",
  "svg/award--award.svg", "svg/书本火炬-校徽.svg", "svg/书本火炬橄榄枝.svg",
  "svg/内置示例-五角星.svg", "svg/阅读成就徽章书本SVG (1).svg",
  "svg/麦穗书本.svg", "svg/麦穗五角星.svg", "svg/齿轮扳手-工业风.svg"
)

if (Test-Path $Out) { Remove-Item $Out -Force }
git -C $Repo archive --format=zip -o $Out HEAD -- $keep
if ($LASTEXITCODE -ne 0) { throw "git archive 失败" }

# 验证：红色项必须 0 命中；.env.example 必须为空占位
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::OpenRead($Out)
$entries = @($zip.Entries | ForEach-Object { $_.FullName })
$zip.Dispose()

$redPatterns = @(
  'plan/*', 'scripts/*', 'DEBUG-NOTES*', '图片/生成稿/*', '图片/目标效果*', '画面约束*',
  'svg/*样例*', 'svg/*前置*', 'svg/*首轮*', 'svg/*对勾月桂*'
)
$hits = @($entries | Where-Object { $e = $_; @($redPatterns | Where-Object { $e -like $_ }).Count -gt 0 })
if ($hits.Count -gt 0) {
  Write-Output "!! 红色项泄漏："
  $hits | ForEach-Object { Write-Output "   $_" }
  throw "验证未通过"
}

# .env.example 空占位校验
$z2 = [System.IO.Compression.ZipFile]::OpenRead($Out)
$envExample = $z2.GetEntry("server/.env.example")
if ($envExample) {
  $r = New-Object System.IO.StreamReader($envExample.Open())
  $c = $r.ReadToEnd(); $r.Close()
  if ($c -match 'ark-[A-Za-z0-9]{4,}') { throw "!! server/.env.example 含疑似真实 key" }
}
$z2.Dispose()

Write-Output "OK：干净包已生成并验证通过（$($entries.Count) 个条目）"
Write-Output $Out
