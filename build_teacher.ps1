$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$compiler = Join-Path ${env:LOCALAPPDATA} 'Programs\Inno Setup 6\ISCC.exe'
if (-not (Test-Path -LiteralPath $compiler)) {
    $compiler = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'
}
if (-not (Test-Path -LiteralPath $compiler)) { throw 'Inno Setup 6 is required.' }
if (-not (Test-Path -LiteralPath 'teacher-public.pem')) { throw 'Start the teacher server first to create teacher-public.pem.' }
& $python -m PyInstaller --noconfirm --clean --windowed --onedir --name ClassroomTeacher --collect-all customtkinter --add-data 'teacher-public.pem;.' teacher.py
if ($LASTEXITCODE -ne 0) { throw 'Teacher application build failed.' }
& $compiler 'teacher_installer.iss'
if ($LASTEXITCODE -ne 0) { throw 'Teacher installer build failed.' }
Write-Host 'Ready: installer-output\ClassroomTeacher-Setup.exe'
