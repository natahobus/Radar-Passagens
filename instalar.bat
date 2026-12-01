@echo off
REM Cria o ambiente virtual e instala as dependencias (rodar uma vez)
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
if not exist .env copy .env.example .env
echo.
echo Pronto. Abra o arquivo .env e cole o token do bot do Telegram.
pause
