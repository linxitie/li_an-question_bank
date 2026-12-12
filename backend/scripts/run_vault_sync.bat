@echo off
chcp 65001 >nul
REM P2 知识库同步任务入口：供 Windows 任务计划程序每 5 分钟调用
REM 工作目录必须切到 backend，否则 python -m scripts.vault_sync 找不到模块
cd /d "D:\砺安题库\li_an-question_bank\backend"
".venv\Scripts\python.exe" -m scripts.vault_sync sync --apply
