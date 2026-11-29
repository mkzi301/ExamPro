@echo off
if not exist venv\Scripts\activate.bat (
    echo [ERROR] Virtual environment not found. Please run setup.bat first.
    pause
    exit /b 1
)

call venv\Scripts\activate.bat
echo Starting ExamPro on http://127.0.0.1:5000 ...
python run.py

