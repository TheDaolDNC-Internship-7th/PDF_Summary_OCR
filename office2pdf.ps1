<#
.SYNOPSIS
  폴더(하위 폴더 포함) 안의 오피스 파일을 LibreOffice로 PDF 변환한다. PDF는 원본 옆에 만든다.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\office2pdf.ps1
  powershell -ExecutionPolicy Bypass -File .\office2pdf.ps1 -Root .\deliverables\300_구현
  powershell -ExecutionPolicy Bypass -File .\office2pdf.ps1 -Force      # 최신 PDF도 다시 변환
  powershell -ExecutionPolicy Bypass -File .\office2pdf.ps1 -NoExcelFit # 엑셀 페이지 맞춤 끄기

  엑셀은 office2pdf_calc.py(같은 폴더)로 변환한다: 내용 폭이 세로 A4를 넘는 시트는
  가로 방향 + 너비 1페이지 맞춤으로 바꿔 PDF로 만든다. 원본 엑셀 파일은 수정하지 않는다.
#>
param(
    [string]$Root = ".\deliverables",
    [switch]$Force,
    [switch]$NoExcelFit     # 엑셀 가로/너비 맞춤을 끄고 그대로 변환
)

$ErrorActionPreference = "Stop"

# 1) soffice.exe 찾기: Program Files → Program Files (x86) → PATH
function Find-Soffice {
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)})) {
        if ($base) {
            $p = Join-Path $base "LibreOffice\program\soffice.exe"
            if (Test-Path $p) { return $p }
        }
    }
    $cmd = Get-Command soffice.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

$soffice = Find-Soffice
if (-not $soffice) {
    Write-Host "LibreOffice(soffice.exe)를 찾지 못했습니다. 먼저 설치하세요:" -ForegroundColor Red
    Write-Host "  winget install --id TheDocumentFoundation.LibreOffice -e"
    exit 1
}
if (-not (Test-Path $Root)) {
    Write-Host "폴더가 없습니다: $Root" -ForegroundColor Red
    exit 1
}

# 2) LibreOffice 창이 열려 있으면 변환이 조용히 건너뛰어질 수 있어 별도 프로필로 실행한다.
if (Get-Process soffice* -ErrorAction SilentlyContinue) {
    Write-Host "참고: LibreOffice가 실행 중입니다. 별도 프로필로 변환하지만, 문제가 생기면 창을 닫고 다시 실행하세요." -ForegroundColor Yellow
}
$profileDir = Join-Path $env:TEMP "office2pdf_profile"
$profileUri = "file:///" + ($profileDir -replace '\\', '/')

# 3) 변환
$files = Get-ChildItem $Root -Recurse -File -Include *.docx, *.doc, *.pptx, *.ppt, *.xlsx, *.xls |
    Where-Object { $_.Name -notlike '~$*' }     # 열려 있는 오피스 임시파일 제외

$skip = 0
$todo = @()      # @{ File; Pdf; Before }
foreach ($f in $files) {
    $pdf = [IO.Path]::ChangeExtension($f.FullName, "pdf")
    if (-not $Force -and (Test-Path $pdf) -and ((Get-Item $pdf).LastWriteTime -ge $f.LastWriteTime)) {
        Write-Host "건너뜀(최신): $($f.Name)" -ForegroundColor DarkGray
        $skip++; continue
    }
    $before = if (Test-Path $pdf) { (Get-Item $pdf).LastWriteTime } else { $null }
    $todo += [pscustomobject]@{ File = $f; Pdf = $pdf; Before = $before }
}

# 엑셀: LibreOffice 내장 Python으로 넓은 시트를 가로 + 너비 1페이지 맞춤 후 변환 (원본은 수정 안 함)
$lopython = Join-Path (Split-Path $soffice) "python.exe"
$calcScript = Join-Path $PSScriptRoot "office2pdf_calc.py"
$useCalcFit = (-not $NoExcelFit) -and (Test-Path $lopython) -and (Test-Path $calcScript)
if (-not $NoExcelFit -and -not $useCalcFit) {
    Write-Host "참고: LibreOffice python.exe 또는 office2pdf_calc.py가 없어 엑셀은 페이지 맞춤 없이 변환합니다." -ForegroundColor Yellow
}
$excel = @($todo | Where-Object { $useCalcFit -and $_.File.Extension -in '.xlsx', '.xls' })
$others = @($todo | Where-Object { $excel -notcontains $_ })

foreach ($t in $others) {
    Write-Host "변환 중: $($t.File.FullName)"
    & $soffice "-env:UserInstallation=$profileUri" --headless --norestore `
        --convert-to pdf --outdir $t.File.DirectoryName $t.File.FullName | Out-Null
}
if ($excel.Count -gt 0) {
    Write-Host "엑셀 변환 중 ($($excel.Count)개, 넓은 시트는 가로 + 너비 1페이지 맞춤)"
    $listFile = Join-Path $env:TEMP "office2pdf_excel_list.txt"
    [IO.File]::WriteAllLines($listFile, [string[]]($excel | ForEach-Object { $_.File.FullName }), (New-Object Text.UTF8Encoding $false))
    $env:PYTHONIOENCODING = "utf-8"
    $prevEnc = [Console]::OutputEncoding
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    try { & $lopython $calcScript $soffice $listFile | ForEach-Object { Write-Host $_ } }
    finally { [Console]::OutputEncoding = $prevEnc; Remove-Item $listFile -ErrorAction SilentlyContinue }
}

# 결과 확인: PDF가 새로 생기거나 갱신됐는지
$ok = 0; $fail = @()
foreach ($t in $todo) {
    if ((Test-Path $t.Pdf) -and ($null -eq $t.Before -or (Get-Item $t.Pdf).LastWriteTime -gt $t.Before)) {
        $ok++
    } else {
        Write-Host "  실패: $($t.File.Name)" -ForegroundColor Red
        $fail += $t.File.FullName
    }
}

Write-Host ""
Write-Host "완료 — 변환 $ok, 건너뜀 $skip, 실패 $($fail.Count) (전체 $($files.Count))" -ForegroundColor Green
if ($fail.Count -gt 0) {
    $fail | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
    exit 1
}
