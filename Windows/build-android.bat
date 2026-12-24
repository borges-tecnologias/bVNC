@echo off
rem Compila o app Android no Windows e copia o APK para dist\
rem Requisitos: JDK 17+ (JAVA_HOME) e Android SDK (ANDROID_HOME ou Android Studio padrao)
setlocal
set "ROOT=%~dp0.."
rem Versao lida de agent\agent.py (VERSION = "x.y.z"), a mesma do Ubuntu e do .deb
for /f tokens^=2^ delims^=^" %%v in ('findstr /b /c:"VERSION = " "%ROOT%\agent\agent.py"') do set "VERSION=%%v"

if "%JAVA_HOME%"=="" (
    if exist "%ProgramFiles%\Android\Android Studio\jbr\bin\java.exe" (
        set "JAVA_HOME=%ProgramFiles%\Android\Android Studio\jbr"
    ) else (
        echo [ERRO] Defina JAVA_HOME apontando para um JDK 17 ou mais novo.
        exit /b 1
    )
)
if "%ANDROID_HOME%"=="" set "ANDROID_HOME=%LOCALAPPDATA%\Android\Sdk"
if not exist "%ANDROID_HOME%\platforms" (
    echo [ERRO] Android SDK nao encontrado em "%ANDROID_HOME%". Instale pelo Android Studio ou defina ANDROID_HOME.
    exit /b 1
)

rem O Gradle exige barras normais e ":" escapado no local.properties
set "SDK=%ANDROID_HOME:\=/%"
set "SDK=%SDK::=\:%"
> "%ROOT%\android\local.properties" echo sdk.dir=%SDK%

pushd "%ROOT%\android"
call gradlew.bat assembleDebug --console=plain
if errorlevel 1 (
    popd
    echo [ERRO] Falha na compilacao.
    exit /b 1
)
popd

if not exist "%ROOT%\dist" mkdir "%ROOT%\dist"
copy /y "%ROOT%\android\app\build\outputs\apk\debug\app-debug.apk" "%ROOT%\dist\vncponte-%VERSION%.apk" >nul
echo.
echo APK pronto: dist\vncponte-%VERSION%.apk
endlocal
