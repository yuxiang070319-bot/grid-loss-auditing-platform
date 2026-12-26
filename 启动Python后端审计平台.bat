@echo off
chcp 65001 >nul
echo 正在启动低压台区线损对称计量与边界感知审计平台 (Python SDK 后端)...
start "" "http://127.0.0.1:5058"
python "%~dp002_prototype\app\server.py"
pause
