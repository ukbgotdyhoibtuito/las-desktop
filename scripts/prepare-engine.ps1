param(
    [string]$DestinationRoot = "runtime/llama"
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
$releases = Invoke-RestMethod -Uri "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=20" -Headers $headers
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

Invoke-WebRequest -Uri $cpuAsset.browser_download_url -OutFile $cpuZip -Headers $headers
Invoke-WebRequest -Uri $vulkanAsset.browser_download_url -OutFile $vulkanZip -Headers $headers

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

$licensePath = Join-Path $destination "THIRD-PARTY-LICENSE.txt"
Invoke-WebRequest -Uri "https://raw.githubusercontent.com/ggml-org/llama.cpp/master/LICENSE" -OutFile $licensePath -Headers $headers

Remove-Item -Recurse -Force $downloadRoot
Write-Host "Engine ready: $destination"
