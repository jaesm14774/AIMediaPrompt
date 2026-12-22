# Run once. Adds a database `aimediaprompt` with its own account to the MySQL in the docker_db container,
# writes the login to config\credentials\mysql.env (git-ignored), and imports the existing Daily\ history.
# The MySQL root password is used only inside the container; it is never printed or saved.
# Other projects' databases are not touched. Safe to run again: it keeps the same password and data.
param([string]$Container = 'docker_db', [int]$Port = 8787, [string]$Python = 'python')
Set-Location (Split-Path $PSScriptRoot -Parent)
$secret = if ($env:DAILY_MYSQL_ENV) { $env:DAILY_MYSQL_ENV } else { 'config\credentials\mysql.env' }
$env:PYTHONUTF8 = '1'
function Assert-Ok($step) { if ($LASTEXITCODE -ne 0) { Write-Host "STOPPED at: $step"; exit 1 } }

& $Python -c "import pymysql, cryptography"
if ($LASTEXITCODE -ne 0) { & $Python -m pip install "pymysql[rsa]>=1.1.0"; Assert-Ok 'install the driver' }

$password = $null
if (Test-Path $secret) { $password = (Get-Content $secret | Where-Object { $_ -match '^password=' } | Select-Object -First 1) -replace '^password=', '' }
if (-not $password) {
    $bytes = New-Object byte[] 24
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create(); $rng.GetBytes($bytes); $rng.Dispose()
    $password = -join ($bytes | ForEach-Object { $_.ToString('x2') })
}
# The second grant is for the unit tests: throwaway databases named aimediaprompt_test_<pid>.
$sql = "CREATE DATABASE IF NOT EXISTS aimediaprompt CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;" +
       "CREATE USER IF NOT EXISTS 'aimediaprompt'@'%' IDENTIFIED BY '$password';" +
       "ALTER USER 'aimediaprompt'@'%' IDENTIFIED BY '$password';" +
       "GRANT ALL PRIVILEGES ON ``aimediaprompt``.* TO 'aimediaprompt'@'%';" +
       "GRANT ALL PRIVILEGES ON ``aimediaprompt\_test\_%``.* TO 'aimediaprompt'@'%';"
$sql | docker exec -i $Container sh -c 'MYSQL_PWD=$MYSQL_ROOT_PASSWORD exec mysql -uroot'; Assert-Ok 'create the database'

New-Item -ItemType Directory -Force (Split-Path $secret) | Out-Null
"host=127.0.0.1", "port=$Port", "user=aimediaprompt", "password=$password", "database=aimediaprompt" | Set-Content -Encoding ascii $secret
& $Python scripts\daily_post.py db sync; Assert-Ok 'create the tables and import the history'
Write-Host "Done. Records are now in MySQL database 'aimediaprompt' (port $Port)."
