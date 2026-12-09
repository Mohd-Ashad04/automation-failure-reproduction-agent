# AFRA Verification Script
# Executes non-destructive health and quality checks across the project.
# Usage: .\scripts\verify.ps1

param(
    [switch]$VerboseOutput
)

$ErrorActionPreference = "Continue"
$failedChecks = 0
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $repoRoot -ErrorAction Stop

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "      AFRA - Quality & Health Verification Suite          " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host ""

# 1. Python Environment Check
Write-Host "[1/7] Python Virtual Environment Check..." -ForegroundColor Yellow
$pythonExe = ".\.venv\Scripts\python.exe"
if (Test-Path $pythonExe) {
    $pyVersion = & $pythonExe --version
    Write-Host "  [OK] Found Python: $pyVersion" -ForegroundColor Green
} else {
    Write-Host "  [FAIL] .venv\Scripts\python.exe not found. Setup venv first." -ForegroundColor Red
    $failedChecks++
}
Write-Host ""

# 2. Automated Test Suite (Pytest)
Write-Host "[2/7] Running Automated Regression Test Suite (pytest)..." -ForegroundColor Yellow
if (Test-Path $pythonExe) {
    $pytestOutput = & $pythonExe -m pytest -q -o pythonpath=src 2>&1
    if ($LASTEXITCODE -eq 0) {
        Write-Host "  [OK] Pytest Passed: $pytestOutput" -ForegroundColor Green
    } else {
        Write-Host "  [FAIL] Pytest failed with exit code $LASTEXITCODE" -ForegroundColor Red
        Write-Host $pytestOutput -ForegroundColor DarkRed
        $failedChecks++
    }
} else {
    Write-Host "  [SKIP] Skipping pytest (Python not found)" -ForegroundColor DarkYellow
}
Write-Host ""

# 3. Code Linter (Ruff)
Write-Host "[3/7] Running Code Linter (ruff)..." -ForegroundColor Yellow
if (Test-Path $pythonExe) {
    $ruffOutput = & $pythonExe -m ruff check . 2>&1
    if ($LASTEXITCODE -eq 0) {
        Write-Host "  [OK] Ruff Passed: All checks passed!" -ForegroundColor Green
    } else {
        Write-Host "  [FAIL] Ruff reported linting violations" -ForegroundColor Red
        Write-Host $ruffOutput -ForegroundColor DarkRed
        $failedChecks++
    }
} else {
    Write-Host "  [SKIP] Skipping ruff (Python not found)" -ForegroundColor DarkYellow
}
Write-Host ""

# 4. Strict Type Checker (Mypy)
Write-Host "[4/7] Running Static Type Checker (mypy)..." -ForegroundColor Yellow
if (Test-Path $pythonExe) {
    $mypyOutput = & $pythonExe -m mypy --strict src/afra 2>&1
    if ($LASTEXITCODE -eq 0) {
        Write-Host "  [OK] Mypy Passed: No type issues found!" -ForegroundColor Green
    } else {
        Write-Host "  [FAIL] Mypy reported type violations" -ForegroundColor Red
        Write-Host $mypyOutput -ForegroundColor DarkRed
        $failedChecks++
    }
} else {
    Write-Host "  [SKIP] Skipping mypy (Python not found)" -ForegroundColor DarkYellow
}
Write-Host ""

# 5. Git Diff Formatting / Whitespace Check
Write-Host "[5/7] Checking Git Diff Formatting & Whitespace..." -ForegroundColor Yellow
if (Get-Command git -ErrorAction SilentlyContinue) {
    $gitCheck = git diff --check 2>&1
    $worktreeExitCode = $LASTEXITCODE
    $stagedCheck = & git diff --cached --check 2>&1
    if ($worktreeExitCode -eq 0 -and $LASTEXITCODE -eq 0) {
        Write-Host "  [OK] Git diff check clean (no whitespace or syntax errors)" -ForegroundColor Green
    } else {
        Write-Host "  [FAIL] Git diff check failed:" -ForegroundColor Red
        Write-Host $gitCheck -ForegroundColor DarkYellow
        Write-Host $stagedCheck -ForegroundColor DarkYellow
        $failedChecks++
    }
} else {
    Write-Host "  [FAIL] Git CLI not found in PATH" -ForegroundColor Red
    $failedChecks++
}
Write-Host ""

# 6. Git Status Inspection
Write-Host "[6/7] Inspecting Git Working Tree..." -ForegroundColor Yellow
if (Get-Command git -ErrorAction SilentlyContinue) {
    $branch = git branch --show-current
    Write-Host "  Active Branch: $branch" -ForegroundColor Cyan
    git status --short
} else {
    Write-Host "  [SKIP] Git CLI not found in PATH" -ForegroundColor DarkYellow
}
Write-Host ""

# 7. Core Architectural Deliverables Check
Write-Host "[7/7] Verifying Architectural & Operational Deliverables..." -ForegroundColor Yellow
$essentialFiles = @(
    "AGENTS.md",
    "pyproject.toml",
    "src\afra\models.py",
    "src\afra\intake\report_loader.py",
    "src\afra\evidence\normalize.py",
    ".agents\skills\afra-backend\SKILL.md",
    ".agents\skills\afra-ai-engineering\SKILL.md",
    ".agents\skills\afra-security\SKILL.md",
    ".agents\skills\afra-testing\SKILL.md",
    ".agents\skills\afra-release\SKILL.md",
    ".codex\config.toml",
    ".codex\agents\repo_auditor.toml",
    ".codex\agents\security_reviewer.toml",
    "docs\ARCHITECTURE.md",
    "docs\THREAT_MODEL.md",
    "docs\API_CONTRACTS.md",
    "docs\EXECUTION_PLAN.md",
    "docs\PROJECT_STATE.md",
    "docs\DECISIONS.md",
    "docs\DAILY_LOG.md"
)

$missingCount = 0
foreach ($file in $essentialFiles) {
    if (Test-Path $file) {
        if ($VerboseOutput) { Write-Host "  [OK] $file" -ForegroundColor DarkGreen }
    } else {
        Write-Host "  [MISSING] $file" -ForegroundColor Red
        $missingCount++
    }
}

if ($missingCount -eq 0) {
    Write-Host "  [OK] All $($essentialFiles.Count) essential architecture files present!" -ForegroundColor Green
} else {
    Write-Host "  [FAIL] $missingCount required files are missing!" -ForegroundColor Red
    $failedChecks++
}
Write-Host ""

# Final Verdict Summary
Write-Host "==========================================================" -ForegroundColor Cyan
Pop-Location
if ($failedChecks -eq 0) {
    Write-Host "   VERDICT: ALL LOCAL CHECKS PASSED                      " -ForegroundColor Green
    Write-Host "==========================================================" -ForegroundColor Cyan
    exit 0
} else {
    Write-Host "   VERDICT: $failedChecks CHECKS FAILED - REVIEW OUTPUT   " -ForegroundColor Red
    Write-Host "==========================================================" -ForegroundColor Cyan
    exit 1
}
