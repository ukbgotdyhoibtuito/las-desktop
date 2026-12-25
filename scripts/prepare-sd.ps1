param(
    [string]$DestinationRoot = "runtime/sd"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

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
$releases = Invoke-RestMethod -Uri "https://api.github.com/repos/leejet/stable-diffusion.cpp/releases?per_page=20" -Headers $apiHeaders
$selected = $null
$cpuAsset = $null
$vulkanAsset = $null

foreach ($release in $releases) {
    $cpu = $release.assets | Where-Object { $_.name -match '-bin-win-cpu-x64\.zip$' } | Select-Object -First 1
    $vulkan = $release.assets | Where-Object { $_.name -match '-bin-win-vulkan-x64\.zip$' } | Select-Object -First 1
    if ($cpu -and $vulkan) {
        $selected = $release
        $cpuAsset = $cpu
        $vulkanAsset = $vulkan
        break
    }
}

if (-not $selected) {
    throw "CPU/Vulkan Windows x64 stable-diffusion.cpp 패키지가 함께 제공되는 빌드를 찾지 못했습니다."
}

Write-Host "stable-diffusion.cpp build: $($selected.tag_name)"
$cpuZip = Join-Path $downloadRoot "sd-cpu.zip"
$vulkanZip = Join-Path $downloadRoot "sd-vulkan.zip"
Invoke-WebRequest -Uri $cpuAsset.browser_download_url -OutFile $cpuZip -Headers $headers
Invoke-WebRequest -Uri $vulkanAsset.browser_download_url -OutFile $vulkanZip -Headers $headers

$cpuDestination = Join-Path $destination "cpu"
$vulkanDestination = Join-Path $destination "vulkan"
foreach ($folder in @($cpuDestination, $vulkanDestination)) {
    if (Test-Path $folder) { Remove-Item -Recurse -Force $folder }
    New-Item -ItemType Directory -Force -Path $folder | Out-Null
}
Expand-Archive -Path $cpuZip -DestinationPath $cpuDestination -Force
Expand-Archive -Path $vulkanZip -DestinationPath $vulkanDestination -Force

foreach ($folder in @($cpuDestination, $vulkanDestination)) {
    $cli = Get-ChildItem -Path $folder -Include "sd-cli.exe", "sd.exe" -Recurse | Select-Object -First 1
    if (-not $cli) { throw "다운로드한 패키지에서 sd-cli.exe를 찾지 못했습니다: $folder" }
}

$manifest = @{
    engine = "stable-diffusion.cpp"
    build = $selected.tag_name
    source = "https://github.com/leejet/stable-diffusion.cpp"
    downloaded_utc = [DateTime]::UtcNow.ToString("o")
} | ConvertTo-Json -Depth 3
Set-Content -Path (Join-Path $destination "engine-manifest.json") -Value $manifest -Encoding UTF8
Invoke-WebRequest -Uri "https://raw.githubusercontent.com/leejet/stable-diffusion.cpp/master/LICENSE" -OutFile (Join-Path $destination "THIRD-PARTY-LICENSE.txt") -Headers $headers

Remove-Item -Recurse -Force $downloadRoot
Write-Host "Image engine ready: $destination"
