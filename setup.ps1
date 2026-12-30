$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "Creating virtual environment..."
python -m venv .venv

Write-Host "Installing dependencies..."
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt

Write-Host ""
Write-Host "Setup complete."
Write-Host "Start AutoReg with:"
Write-Host "  .\.venv\Scripts\python.exe main.py"
Write-Host "Then open http://127.0.0.1:5000/ and create the first account."
