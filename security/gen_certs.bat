@echo off
REM =============================================================================
REM security/gen_certs.bat
REM Place this file at:  multiplayer-game-engine/security/gen_certs.bat
REM
REM Windows version of the certificate generator.
REM Requires openssl.exe to be installed and in PATH.
REM
REM Download OpenSSL for Windows:
REM   https://slproweb.com/products/Win32OpenSSL.html
REM   (get Win64 Light version, it installs openssl.exe)
REM
REM Run this file:
REM   cd security
REM   gen_certs.bat
REM =============================================================================

echo Generating self-signed SSL certificate...
echo.

cd /d "%~dp0"

openssl req -x509 ^
    -newkey rsa:2048 ^
    -keyout server.key ^
    -out server.crt ^
    -days 365 ^
    -nodes ^
    -subj "/CN=GameServer/O=UniProject/C=IN"

if %ERRORLEVEL% == 0 (
    echo.
    echo Certificate generated successfully!
    echo   server.key  - private key
    echo   server.crt  - certificate
) else (
    echo.
    echo ERROR: openssl not found.
    echo Download from: https://slproweb.com/products/Win32OpenSSL.html
    echo After installing, run this script again.
)

pause
