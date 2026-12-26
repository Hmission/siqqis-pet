#Requires -Version 5.1
<#
.SYNOPSIS
  将本机阿里云 Nginx 证书包 + 仓库内 glass 反代配置上传到 ECS，并 reload nginx。

.DESCRIPTION
  需已能 SSH 登录目标机（推荐密钥）。Cursor/助手环境通常无你的 ECS 私钥，故本脚本由你在本机 PowerShell 执行。

.PARAMETER SshTarget
  例如 root@39.96.187.73 或 ubuntu@<公网IP>

.PARAMETER IdentityFile
  本机 OpenSSH 私钥路径（.pem 下载密钥，非 SSL 证书）

.PARAMETER CertDir
  解压后的证书目录（内含 glass.onetake.world.pem / glass.onetake.world.key）

.PARAMETER RepoRoot
  仓库根目录；默认为本脚本上两级（OneTakeMVP）

.EXAMPLE
  .\scripts\deploy\glass_ecs_nginx_ssl.ps1 `
    -SshTarget root@39.96.187.73 `
    -IdentityFile C:/Users/<USER>\.ssh\aliyun_ecs.pem `
    -CertDir C:/Users/<USER>\Downloads\24151715_glass.onetake.world_nginx
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [string] $SshTarget = "root@39.96.187.73",

    [Parameter(Mandatory = $true)]
    [string] $IdentityFile,

    [Parameter(Mandatory = $false)]
    [string] $CertDir = "C:/Users/<USER>\Downloads\24151715_glass.onetake.world_nginx",

    [Parameter(Mandatory = $false)]
    [string] $RepoRoot = "",

    [switch] $DryRun
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $IdentityFile)) {
    throw "IdentityFile 不存在: $IdentityFile"
}
$pemTls = Join-Path $CertDir "glass.onetake.world.pem"
$keyTls = Join-Path $CertDir "glass.onetake.world.key"
if (-not (Test-Path -LiteralPath $pemTls)) { throw "缺少: $pemTls" }
if (-not (Test-Path -LiteralPath $keyTls)) { throw "缺少: $keyTls" }

if (-not $RepoRoot) {
    $RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
}
$nginxExample = Join-Path $RepoRoot "docs\operations\nginx\glass.onetake.world.conf.example"
if (-not (Test-Path -LiteralPath $nginxExample)) {
    throw "缺少仓库内 Nginx 示例: $nginxExample"
}

$sshBase = @("-i", $IdentityFile, "-o", "StrictHostKeyChecking=accept-new", "-o", "BatchMode=yes")
function Invoke-Scp {
    param([string[]] $Args)
    & scp.exe @sshBase @Args
    if ($LASTEXITCODE -ne 0) { throw "scp 失败: exit $LASTEXITCODE" }
}
function Invoke-Ssh {
    param([string] $RemoteBash)
    $RemoteBash | & ssh.exe @sshBase $SshTarget "bash -s"
    if ($LASTEXITCODE -ne 0) { throw "ssh 失败: exit $LASTEXITCODE" }
}

Write-Host "目标: $SshTarget"
Write-Host "证书目录: $CertDir"
if ($DryRun) {
    Write-Host "[DryRun] 将 scp 证书与 conf，并远程 nginx -t + reload"
    exit 0
}

Invoke-Scp -Args @(
    $pemTls,
    "${SshTarget}:/tmp/glass.onetake.world.pem"
)
Invoke-Scp -Args @(
    $keyTls,
    "${SshTarget}:/tmp/glass.onetake.world.key"
)
Invoke-Scp -Args @(
    $nginxExample,
    "${SshTarget}:/tmp/glass.onetake.world.nginx.conf"
)

$remote = @'
set -euo pipefail
if ! command -v nginx >/dev/null 2>&1; then
  echo "未找到 nginx，请先安装: yum install -y nginx 或 apt install -y nginx" >&2
  exit 1
fi
sudo install -d -m 755 /etc/nginx/ssl/glass.onetake.world
sudo install -m 644 /tmp/glass.onetake.world.pem /etc/nginx/ssl/glass.onetake.world/
sudo install -m 600 /tmp/glass.onetake.world.key /etc/nginx/ssl/glass.onetake.world/
sudo chown root:root /etc/nginx/ssl/glass.onetake.world/glass.onetake.world.pem /etc/nginx/ssl/glass.onetake.world/glass.onetake.world.key
sudo cp /tmp/glass.onetake.world.nginx.conf /etc/nginx/conf.d/glass.onetake.world.conf
sudo nginx -t
sudo systemctl reload nginx
echo "nginx reload OK"
'@

Invoke-Ssh -RemoteBash $remote
Write-Host "完成。请确认安全组已放行 443，并设置 GLASS_BRIDGE_WS_URL 后重启 API。"
