$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$compiler = Join-Path ${env:LOCALAPPDATA} 'Programs\Inno Setup 6\ISCC.exe'
if (-not (Test-Path -LiteralPath $compiler)) {
    $compiler = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'
}
if (-not (Test-Path -LiteralPath $compiler)) { throw 'Не найден Inno Setup 6. Установите его и повторите сборку.' }
if (-not (Test-Path -LiteralPath 'teacher-public.pem')) { throw 'Сначала запустите сервер преподавателя, чтобы подготовить teacher-public.pem.' }
& $python -m PyInstaller --noconfirm --clean --windowed --onedir --name 'Хост окна консоли' --collect-all customtkinter --add-data 'teacher-public.pem;.' --add-data 'student-icon.ico;.' --icon 'student-icon.ico' student.py
if ($LASTEXITCODE -ne 0) { throw 'Не удалось собрать приложение ученика.' }
& $compiler 'student_installer.iss'
if ($LASTEXITCODE -ne 0) { throw 'Не удалось собрать установщик.' }
Write-Host 'Готово: installer-output\ClassroomStudent-Setup.exe'
