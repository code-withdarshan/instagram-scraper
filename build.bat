@echo off
REM Build InstaScraper.exe via PyInstaller.
REM Requires: py -m pip install pyinstaller

echo === Installing PyInstaller (if missing) ===
py -m pip install --upgrade pyinstaller

echo.
echo === Cleaning previous build ===
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo.
echo === Building (this takes 2-5 minutes) ===
py -m PyInstaller InstaScraper.spec --clean --noconfirm
if errorlevel 1 (
    echo.
    echo BUILD FAILED. See output above.
    pause
    exit /b 1
)

echo.
echo === Done ===
echo The app is in dist\InstaScraper\
echo Run dist\InstaScraper\InstaScraper.exe to launch.
echo.
echo To distribute: zip the entire dist\InstaScraper folder and send.
pause
