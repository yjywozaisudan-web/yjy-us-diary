<#
  YJY 美股日记 · 跨机数据同步（GitHub 加密通道）
  用法：
    同步数据.ps1 -Mode Auto       自动判断：远端更新就下载，本地更新就上传
    同步数据.ps1 -Mode Upload     强制上传本机数据
    同步数据.ps1 -Mode Download   强制下载远端数据（会先备份本地）
    同步数据.ps1 -Mode Status     只看两边时间和指纹
  兼容 Windows PowerShell 5.1
#>
param(
  [ValidateSet('Auto','Upload','Download','Status')]
  [string]$Mode = 'Auto',
  [switch]$Force
)

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# ================= 配置 =================
$Repo      = 'yjywozaisudan-web/yjy-us-diary'
$Tag       = 'data'
$AssetName = 'yjy_us_data.enc'
$KeyFile   = Join-Path $env:USERPROFILE '.yjy_diary\key.txt'
$AppDir    = 'C:\Users\Administrator\Desktop\美股跟踪'
$Files     = @('美股跟踪数据.json','手机版_美股跟踪.html','version.json')
$DataFile  = '美股跟踪数据.json'
$KeepBak   = 3
# =======================================

function Write-Head($t){ Write-Host ""; Write-Host "=== $t ===" -ForegroundColor Cyan }

function Get-Token {
  $p = Join-Path $env:USERPROFILE '.yjy_diary\token.txt'
  if(-not (Test-Path $p)){ throw "缺少令牌文件：$p" }
  (Get-Content $p -Raw).Trim()
}

function Get-KeyBytes {
  if(-not (Test-Path $KeyFile)){ throw "缺少密钥文件：$KeyFile" }
  $hex = (Get-Content $KeyFile -Raw).Trim()
  $bytes = New-Object byte[] ($hex.Length/2)
  for($i=0;$i -lt $bytes.Length;$i++){ $bytes[$i] = [Convert]::ToByte($hex.Substring($i*2,2),16) }
  $bytes
}

function Protect-Bytes([byte[]]$plain, [byte[]]$key){
  $salt = New-Object byte[] 16
  $iv   = New-Object byte[] 16
  $rng  = [Security.Cryptography.RandomNumberGenerator]::Create()
  $rng.GetBytes($salt); $rng.GetBytes($iv); $rng.Dispose()
  $kdf = New-Object Security.Cryptography.Rfc2898DeriveBytes($key, $salt, 100000)
  $aes = [Security.Cryptography.Aes]::Create()
  $aes.KeySize = 256; $aes.Mode = 'CBC'; $aes.Padding = 'PKCS7'
  $aes.Key = $kdf.GetBytes(32); $aes.IV = $iv
  $enc = $aes.CreateEncryptor()
  $ct  = $enc.TransformFinalBlock($plain, 0, $plain.Length)
  $aes.Dispose(); $kdf.Dispose()
  [byte[]]($salt + $iv + $ct)
}

function Unprotect-Bytes([byte[]]$blob, [byte[]]$key){
  $salt = $blob[0..15]; $iv = $blob[16..31]; $ct = $blob[32..($blob.Length-1)]
  # PowerShell 切片会产生 object[]，转回 byte[]
  $salt = [byte[]]$salt; $iv = [byte[]]$iv; $ct = [byte[]]$ct
  $kdf = New-Object Security.Cryptography.Rfc2898DeriveBytes($key, $salt, 100000)
  $aes = [Security.Cryptography.Aes]::Create()
  $aes.KeySize = 256; $aes.Mode = 'CBC'; $aes.Padding = 'PKCS7'
  $aes.Key = $kdf.GetBytes(32); $aes.IV = $iv
  $dec = $aes.CreateDecryptor()
  $pt  = $dec.TransformFinalBlock($ct, 0, $ct.Length)
  $aes.Dispose(); $kdf.Dispose()
  [byte[]]$pt
}

function Get-Sha256([string]$path){
  $s = [IO.File]::OpenRead($path)
  $sha = [Security.Cryptography.SHA256]::Create()
  $h = $sha.ComputeHash($s)
  $s.Close(); $sha.Dispose()
  (($h | ForEach-Object { $_.ToString('x2') }) -join '')
}

function New-Package {
  $tmp = Join-Path $env:TEMP ("yjypkg_" + [guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Path $tmp | Out-Null
  foreach($f in $Files){
    $src = Join-Path $AppDir $f
    if(Test-Path -LiteralPath $src){ Copy-Item -LiteralPath $src -Destination (Join-Path $tmp $f) -Force }
  }
  $meta = [ordered]@{
    ts          = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    tsUnix      = [int64]((Get-Date).ToUniversalTime() - [datetime]'1970-01-01').TotalSeconds
    machine     = $env:COMPUTERNAME
    dataSize    = (Get-Item -LiteralPath (Join-Path $AppDir $DataFile)).Length
    dataSha256  = (Get-Sha256 (Join-Path $AppDir $DataFile))
    appVersion  = if(Test-Path (Join-Path $AppDir 'version.json')){ (Get-Content (Join-Path $AppDir 'version.json') -Raw).Trim() } else { '' }
  }
  $meta | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $tmp '_meta.json') -Encoding UTF8
  $zip = Join-Path $env:TEMP ("yjyzip_" + [guid]::NewGuid().ToString('N') + ".zip")
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  [IO.Compression.ZipFile]::CreateFromDirectory($tmp, $zip, [IO.Compression.CompressionLevel]::Optimal, $false)
  Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
  $zip
}

function Expand-Package([string]$zip, [string]$destDir){
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  [IO.Compression.ZipFile]::ExtractToDirectory($zip, $destDir)
  $metaPath = Join-Path $destDir '_meta.json'
  if(Test-Path -LiteralPath $metaPath){ Get-Content -LiteralPath $metaPath -Raw | ConvertFrom-Json }
}

function Get-Release {
  param([switch]$Create)
  $h = @{ Authorization = "token $(Get-Token)"; 'User-Agent' = 'yjy-diary'; Accept = 'application/vnd.github+json' }
  try{
    Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/tags/$Tag" -Headers $h -Method Get -TimeoutSec 60
  }catch{
    if($Create){
      $body = @{ tag_name = $Tag; name = '数据快照'; body = 'YJY美股日记 加密数据快照（自动维护）'; draft = $false; prerelease = $false } | ConvertTo-Json
      Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases" -Headers $h -Method Post -Body $body -ContentType 'application/json' -TimeoutSec 60
    } else { $null }
  }
}

function Get-RemoteMeta {
  $tmpEnc = Join-Path $env:TEMP ("yjyenc_" + [guid]::NewGuid().ToString('N'))
  $rel = Get-Release
  if(-not $rel){ return $null }
  $asset = $rel.assets | Where-Object { $_.name -eq $AssetName } | Select-Object -First 1
  if(-not $asset){ return $null }
  $h = @{ Authorization = "token $(Get-Token)"; 'User-Agent' = 'yjy-diary'; Accept = 'application/octet-stream' }
  Invoke-WebRequest -Uri $asset.url -Headers $h -OutFile $tmpEnc -TimeoutSec 300 -UseBasicParsing
  $zip = $tmpEnc + '.zip'
  [IO.File]::WriteAllBytes($zip, (Unprotect-Bytes ([IO.File]::ReadAllBytes($tmpEnc)) (Get-KeyBytes)))
  $metaDir = Join-Path $env:TEMP ("yjymeta_" + [guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Path $metaDir | Out-Null
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $z = [IO.Compression.ZipFile]::OpenRead($zip)
  $e = $z.Entries | Where-Object { $_.Name -eq '_meta.json' } | Select-Object -First 1
  $meta = $null
  if($e){
    $sr = New-Object IO.StreamReader($e.Open())
    $meta = $sr.ReadToEnd() | ConvertFrom-Json
    $sr.Close()
  }
  $z.Dispose()
  $result = [pscustomobject]@{ meta = $meta; encPath = $tmpEnc; zipPath = $zip; remoteSize = $asset.size; updatedAt = $asset.updated_at }
  $result
}

function Upload-Package {
  Write-Head '上传本机数据到 GitHub'
  $zip = New-Package
  $enc = [IO.Path]::ChangeExtension($zip, '.enc')
  [IO.File]::WriteAllBytes($enc, (Protect-Bytes ([IO.File]::ReadAllBytes($zip)) (Get-KeyBytes)))
  $rel = Get-Release -Create
  $h = @{ Authorization = "token $(Get-Token)"; 'User-Agent' = 'yjy-diary'; Accept = 'application/vnd.github+json' }
  foreach($a in ($rel.assets | Where-Object { $_.name -eq $AssetName })){
    Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/assets/$($a.id)" -Headers $h -Method Delete -TimeoutSec 60
    Write-Host ("删除旧资产 id=" + $a.id)
  }
  $up = "https://uploads.github.com/repos/$Repo/releases/$($rel.id)/assets?name=$AssetName"
  $r = Invoke-RestMethod -Uri $up -Headers $h -Method Post -InFile $enc -ContentType 'application/octet-stream' -TimeoutSec 600
  Write-Host ("上传成功：" + $r.name + "  " + $r.size + " B")
  $localSha = Get-Sha256 (Join-Path $AppDir $DataFile)
  Write-Host ("本机数据指纹：" + $localSha.Substring(0,16) + "…  大小 " + (Get-Item (Join-Path $AppDir $DataFile)).Length + " B")
  Remove-Item $zip, $enc -Force -ErrorAction SilentlyContinue
}

function Download-Package {
  Write-Head '从 GitHub 下载最新数据'
  $proc = Get-Process -Name '美股跟踪' -ErrorAction SilentlyContinue
  if($proc -and -not $Force){
    Write-Host '检测到「美股跟踪」正在运行，请先关闭程序再下载（或加 -Force 强制覆盖）。' -ForegroundColor Yellow
    return
  }
  $remote = Get-RemoteMeta
  if(-not $remote){ Write-Host '远端还没有数据快照。' -ForegroundColor Yellow; return }
  $meta = $remote.meta
  Write-Host ("远端快照：" + $meta.ts + "  来自 " + $meta.machine + "  数据 " + $meta.dataSize + " B")

  $stage = Join-Path $env:TEMP ("yjystage_" + [guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Path $stage | Out-Null
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  [IO.Compression.ZipFile]::ExtractToDirectory($remote.zipPath, $stage)

  # 备份现有数据
  $dataPath = Join-Path $AppDir $DataFile
  if(Test-Path -LiteralPath $dataPath){
    $bak = Join-Path $AppDir ("美股跟踪数据_回滚_" + (Get-Date -Format 'yyyyMMdd_HHmm') + ".bak.json")
    Copy-Item -LiteralPath $dataPath -Destination $bak -Force
    Get-ChildItem $AppDir -Filter '美股跟踪数据_回滚_*.bak.json' | Sort-Object LastWriteTime -Descending |
      Select-Object -Skip $KeepBak | ForEach-Object { Remove-Item $_.FullName -Force -ErrorAction SilentlyContinue }
    Write-Host ("已备份原数据：" + (Split-Path $bak -Leaf))
  }
  foreach($f in $Files){
    $s = Join-Path $stage $f
    if(Test-Path -LiteralPath $s){ Copy-Item -LiteralPath $s -Destination (Join-Path $AppDir $f) -Force }
  }
  $newSha = Get-Sha256 $dataPath
  Write-Host ("新数据指纹：" + $newSha.Substring(0,16) + "…  大小 " + (Get-Item $dataPath).Length + " B")
  if($meta.dataSha256 -and ($newSha -ne $meta.dataSha256)){ Write-Host '注意：指纹与远端记录不一致（可能被程序同时写入）。' -ForegroundColor Yellow }
  else { Write-Host '校验通过：与远端记录一致。' -ForegroundColor Green }
  Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
  Remove-Item $remote.encPath, $remote.zipPath -Force -ErrorAction SilentlyContinue
}

function Show-Status {
  Write-Head '本地 vs 远端'
  $dataPath = Join-Path $AppDir $DataFile
  if(Test-Path -LiteralPath $dataPath){
    $i = Get-Item $dataPath
    Write-Host ("本地：" + $i.LastWriteTime.ToString('yyyy-MM-dd HH:mm:ss') + "  " + $i.Length + " B  " + (Get-Sha256 $dataPath).Substring(0,16) + "…  [" + $env:COMPUTERNAME + "]")
  } else { Write-Host '本地：数据文件不存在' }
  $r = Get-RemoteMeta
  if($r -and $r.meta){
    Write-Host ("远端：" + $r.meta.ts + "  " + $r.meta.dataSize + " B  " + $r.meta.dataSha256.Substring(0,16) + "…  [" + $r.meta.machine + "]")
    Remove-Item $r.encPath, $r.zipPath -Force -ErrorAction SilentlyContinue
  } else { Write-Host '远端：暂无快照' }
}

switch($Mode){
  'Upload'   { Upload-Package }
  'Download' { Download-Package }
  'Status'   { Show-Status }
  'Auto' {
    Write-Head '自动同步'
    $r = Get-RemoteMeta
    $dataPath = Join-Path $AppDir $DataFile
    if(-not $r -or -not $r.meta){
      if($r){ Remove-Item $r.encPath, $r.zipPath -Force -ErrorAction SilentlyContinue }
      Write-Host '远端为空，执行首次上传。'
      Upload-Package
    } else {
      $remoteTs = [datetime]::ParseExact($r.meta.ts, 'yyyy-MM-dd HH:mm:ss', $null)
      $localTs  = (Get-Item -LiteralPath $dataPath).LastWriteTime
      $localSha = Get-Sha256 $dataPath
      Write-Host ("远端 " + $remoteTs.ToString('MM-dd HH:mm:ss') + "  |  本地 " + $localTs.ToString('MM-dd HH:mm:ss'))
      Remove-Item $r.encPath, $r.zipPath -Force -ErrorAction SilentlyContinue
      if($localSha -eq $r.meta.dataSha256){ Write-Host '两边一致，无需操作。' -ForegroundColor Green }
      elseif($localTs -gt $remoteTs){ Write-Host '本地较新 → 上传'; Upload-Package }
      else { Write-Host '远端较新 → 下载'; Download-Package }
    }
  }
}
