@echo off
chcp 65001 >nul
REM ============================================================
REM P2 知识库同步 - Windows 任务计划安装脚本
REM 需【以管理员身份运行】本脚本
REM 作用：创建每 5 分钟执行一次 LiAnVaultSync 的计划任务
REM 卸载：schtasks /Delete /TN "LiAnVaultSync" /F
REM ============================================================

set "SCRIPT=%~dp0run_vault_sync.bat"

echo 正在创建计划任务 LiAnVaultSync ...
echo 执行命令: "%SCRIPT%"
echo.

schtasks /Create /TN "LiAnVaultSync" /TR "\"%SCRIPT%\"" /SC MINUTE /MO 5 /F

if %ERRORLEVEL% EQU 0 (
    echo.
    echo [成功] 计划任务已创建，每 5 分钟同步一次。
    echo 查看任务: schtasks /Query /TN "LiAnVaultSync"
    echo 立即测试: schtasks /Run /TN "LiAnVaultSync"
    echo 查看日志: D:\砺安题库\li-an-content-vault\99-系统\sync.log
) else (
    echo.
    echo [失败] 请以管理员身份重新运行本脚本。
)
echo.
pause
