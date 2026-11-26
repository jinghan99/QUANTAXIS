param(
    [ValidateSet('start','stop','restart','status','logs','jupyter')][string]$Action = 'status',
    [ValidateSet('dev')][string]$Environment = 'dev'
)
$ErrorActionPreference = 'Stop'
$profiles = @($Environment)
$services = @($profiles | ForEach-Object { "quantaxis-$_-backend"; if ($_ -eq 'dev') { 'quantaxis-dev-jupyter' } })
switch ($Action) {
    'start' { wsl -d Ubuntu-24.04 -- systemctl --user start @services }
    'restart' { wsl -d Ubuntu-24.04 -- systemctl --user restart @services }
    'stop' { wsl -d Ubuntu-24.04 -- systemctl --user stop @services }
    'status' { wsl -d Ubuntu-24.04 -- systemctl --user --no-pager status @services }
    'logs' { foreach ($profile in $profiles) { wsl -d Ubuntu-24.04 -- tail -n 50 "/home/jinghan/.local/share/quantaxis-local/$profile/logs/backend.service.log" } }
    'jupyter' { wsl -d Ubuntu-24.04 -- cat /home/jinghan/.local/share/quantaxis-local/jupyter-url.txt }
}
if ($LASTEXITCODE -ne 0) { throw "WSL command failed: $LASTEXITCODE" }
