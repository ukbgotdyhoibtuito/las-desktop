param(
    [string]$DestinationRoot = "runtime/llama"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

function Invoke-DownloadWithRetry {
    param(
        [Parameter(Mandatory=$true)][string]$Uri,
        [Parameter(Mandatory=$true)][string]$OutFile,
        [int]$MaxAttempts = 6
    )

    for ($attempt = 1; $attempt -le $MaxAttempts; $attempt++) {
        try {
            if (Test-Path $OutFile) { Remove-Item -Force $OutFile }
            Invoke-WebRequest -Uri $Uri -OutFile $OutFile -Headers $headers -TimeoutSec 120
            if (-not (Test-Path $OutFile) -or (Get-Item $OutFile).Length -eq 0) {
                throw "다운로드 결과 파일이 비어 있습니다."
            }
            return
        }
        catch {
            if (Test-Path $OutFile) { Remove-Item -Force $OutFile -ErrorAction SilentlyContinue }
            if ($attempt -ge $MaxAttempts) {
                throw ("다운로드 실패 (" + $MaxAttempts + "회 시도): " + $Uri + [Environment]::NewLine + $_.Exception.Message)
            }
            $delay = [Math]::Min(30, [Math]::Pow(2, $attempt))
            Write-Warning ("다운로드 일시 오류 (" + $attempt + "/" + $MaxAttempts + "). " + $delay + "초 후 재시도합니다: " + $_.Exception.Message)
            Start-Sleep -Seconds $delay
        }
    }
}

function Save-GitHubLicense {
    param(
        [Parameter(Mandatory=$true)][string]$Repository,
        [Parameter(Mandatory=$true)][string]$Destination
    )

    $rawUri = "https://raw.githubusercontent.com/$Repository/master/LICENSE"
    try {
        Invoke-DownloadWithRetry -Uri $rawUri -OutFile $Destination -MaxAttempts 3
        return
    }
    catch {
        Write-Warning "raw 파일 서버에서 라이선스를 받지 못했습니다. GitHub Contents API로 전환합니다."
    }

    $apiUri = "https://api.github.com/repos/$Repository/contents/LICENSE?ref=master"
    $response = Invoke-RestMethod -Uri $apiUri -Headers $apiHeaders -TimeoutSec 60
    if (-not $response.content) {
        throw "GitHub Contents API에서 라이선스 내용을 받지 못했습니다: $Repository"
    }
    $bytes = [Convert]::FromBase64String(($response.content -replace '\s', ''))
    [System.IO.File]::WriteAllBytes($Destination, $bytes)
    if ((Get-Item $Destination).Length -eq 0) {
        throw "라이선스 파일이 비어 있습니다: $Repository"
    }
}

$destination = [System.IO.Path]::GetFullPath($DestinationRoot)
New-Item -ItemType Directory -Force -Path $destination | Out-Null
$downloadRoot = Join-Path $destination ".download"
New-Item -ItemType Directory -Force -Path $downloadRoot | Out-Null

$headers = @{
    "User-Agent" = "Local-AI-Studio-Desktop-Builder"
    "Accept" = "application/vnd.github+json"
}

# 로그인 없는 API 호출은 공용 IP 한도에 걸리므로 빌드 토큰을 쓴다
$apiHeaders = $headers.Clone()
if ($env:GITHUB_TOKEN) { $apiHeaders["Authorization"] = "Bearer $env:GITHUB_TOKEN" }
$releases = Invoke-RestMethod -Uri "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=20" -Headers $apiHeaders -TimeoutSec 60
$selected = $null
$cpuAsset = $null
$vulkanAsset = $null

foreach ($release in $releases) {
    if (-not $release.prerelease -or $release.tag_name -notmatch '^b\d+$') { continue }
    $cpu = $release.assets | Where-Object { $_.name -eq "llama-$($release.tag_name)-bin-win-cpu-x64.zip" } | Select-Object -First 1
    $vulkan = $release.assets | Where-Object { $_.name -eq "llama-$($release.tag_name)-bin-win-vulkan-x64.zip" } | Select-Object -First 1
    if ($cpu -and $vulkan) {
        $selected = $release
        $cpuAsset = $cpu
        $vulkanAsset = $vulkan
        break
    }
}

if (-not $selected) {
    throw "CPU/Vulkan Windows x64 llama.cpp 패키지가 함께 제공되는 빌드를 찾지 못했습니다."
}

Write-Host "llama.cpp build: $($selected.tag_name)"
$cpuZip = Join-Path $downloadRoot "llama-cpu.zip"
$vulkanZip = Join-Path $downloadRoot "llama-vulkan.zip"

Invoke-DownloadWithRetry -Uri $cpuAsset.browser_download_url -OutFile $cpuZip
Invoke-DownloadWithRetry -Uri $vulkanAsset.browser_download_url -OutFile $vulkanZip

$cpuDestination = Join-Path $destination "cpu"
$vulkanDestination = Join-Path $destination "vulkan"
if (Test-Path $cpuDestination) { Remove-Item -Recurse -Force $cpuDestination }
if (Test-Path $vulkanDestination) { Remove-Item -Recurse -Force $vulkanDestination }
New-Item -ItemType Directory -Force -Path $cpuDestination, $vulkanDestination | Out-Null

Expand-Archive -Path $cpuZip -DestinationPath $cpuDestination -Force
Expand-Archive -Path $vulkanZip -DestinationPath $vulkanDestination -Force

$cpuServer = Get-ChildItem -Path $cpuDestination -Filter "llama-server.exe" -Recurse | Select-Object -First 1
$vulkanServer = Get-ChildItem -Path $vulkanDestination -Filter "llama-server.exe" -Recurse | Select-Object -First 1
if (-not $cpuServer -or -not $vulkanServer) {
    throw "다운로드한 llama.cpp 패키지에서 llama-server.exe를 찾지 못했습니다."
}

$manifest = @{
    engine = "llama.cpp"
    build = $selected.tag_name
    cpu_server = $cpuServer.FullName.Substring($destination.Length).TrimStart('\')
    vulkan_server = $vulkanServer.FullName.Substring($destination.Length).TrimStart('\')
    source = "https://github.com/ggml-org/llama.cpp"
    downloaded_utc = [DateTime]::UtcNow.ToString("o")
} | ConvertTo-Json -Depth 4
Set-Content -Path (Join-Path $destination "engine-manifest.json") -Value $manifest -Encoding UTF8

Save-GitHubLicense -Repository "ggml-org/llama.cpp" -Destination (Join-Path $destination "THIRD-PARTY-LICENSE.txt")

Remove-Item -Recurse -Force $downloadRoot
Write-Host "Engine ready: $destination"
