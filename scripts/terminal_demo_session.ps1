# Terminal capture helper for the README screenshot.
# Run inside a mintty/console window; it executes the first two quick-start
# commands for real and leaves the resulting CLI transcript visible.
$ErrorActionPreference = 'Continue'
try { chcp 65001 > $null } catch {}
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$env:PIP_DISABLE_PIP_VERSION_CHECK = '1'

$repo = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $repo
$Host.UI.RawUI.WindowTitle = 'Meeting Minutes - CLI Demo'
$prompt = 'PS ' + $repo + '>'
Clear-Host

function Show-DemoCommand([string]$command) {
    Write-Host ''
    Write-Host ($prompt + ' ') -NoNewline -ForegroundColor Cyan
    Write-Host $command -ForegroundColor White
}

Show-DemoCommand 'py -3 -m pip install -r requirements.txt --quiet'
& py -3 -m pip install -r requirements.txt --quiet

Show-DemoCommand 'py -3 minutes.py --demo --input examples/sample_meeting.txt --output minutes_demo.docx'
& py -3 minutes.py --demo --input examples/sample_meeting.txt --output minutes_demo.docx
