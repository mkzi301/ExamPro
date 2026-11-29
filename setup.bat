@echo off
echo ============================================
echo   ExamPro: Smart Online Examination Setup
echo ============================================

where py >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python launcher 'py' not found. Please install Python 3.12 from python.org.
    pause
    exit /b 1
)

py -3.12 --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.12 is not installed. Please install Python 3.12 and try again.
    pause
    exit /b 1
)

if not exist venv (
    echo Creating Python 3.12 virtual environment...
    py -3.12 -m venv venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

echo Activating virtual environment...
call venv\Scripts\activate.bat

echo Upgrading pip and installing dependencies...
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Dependency installation failed. Check your internet connection and try again.
    pause
    exit /b 1
)

if not exist .env (
    echo Creating .env from .env.example...
    copy .env.example .env >nul
)

echo Initializing SQLite database and seeding demo data...
python init_db.py --seed
if errorlevel 1 (
    echo [ERROR] Database initialization failed.
    pause
    exit /b 1
)

echo.
echo Setup complete! Run run.bat to start ExamPro at http://127.0.0.1:5000
pause

