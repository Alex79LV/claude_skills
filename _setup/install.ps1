# Установка синхронизации навыков Claude с GitHub на новом компьютере (Windows PowerShell 5.1 и новее).
# Что делает, по шагам:
#   1. Если %USERPROFILE%\.claude\skills ещё не git-копия — клонирует туда https://github.com/Alex79LV/claude_skills.
#      Непустую папку без git не трогает: просит перенести навыки самому.
#   2. Добавляет в %USERPROFILE%\.claude\settings.json три хука: SessionStart (git pull), Stop и SessionEnd
#      (_setup\skills-sync.sh: проверка на секреты, коммит, push). Уже добавленные хуки повторно не вставляет.
#      Перед записью сохраняет копию settings.json.bak-<дата>.
#   3. Дописывает в %USERPROFILE%\.claude\CLAUDE.md правила из claude-md-rule.md — каждое по отдельности, только те,
#      которых там ещё нет (правило узнаётся по заголовку **…** в начале пункта). Поэтому повторный запуск на уже
#      настроенном ПК добавляет новые правила и не дублирует старые. Перед записью сохраняет CLAUDE.md.bak-<дата>.
# ЧИТАЕТ и ПИШЕТ только файлы в %USERPROFILE%\.claude. Нужен Git for Windows (git и bash).
# Запуск: powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\skills\_setup\install.ps1"
#   или до клонирования — скачать этот файл и запустить так же.

$ErrorActionPreference = 'Stop'
$Repo     = 'https://github.com/Alex79LV/claude_skills.git'
$Claude   = Join-Path $env:USERPROFILE '.claude'
$Skills   = Join-Path $Claude 'skills'
$Settings = Join-Path $Claude 'settings.json'
$ClaudeMd = Join-Path $Claude 'CLAUDE.md'
$Utf8     = New-Object System.Text.UTF8Encoding $false   # UTF-8 без BOM, как ждёт Claude Code

# Команды хуков. Выполняются в bash из Git for Windows; $HOME там — %USERPROFILE%.
$PullCmd = 'out=$(git -C "$HOME/.claude/skills" pull --ff-only -q 2>&1) || echo "{\"systemMessage\":\"Навыки: git pull не удался, работаю с локальной копией\"}"'
$SyncCmd = 'bash "$HOME/.claude/skills/_setup/skills-sync.sh"'

function Write-Step($t) { Write-Host "==> $t" -ForegroundColor Cyan }

# ---------- 0. Git ----------
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw 'Не найден git. Установите Git for Windows (https://git-scm.com) и запустите снова.'
}

# ---------- 1. Папка навыков ----------
Write-Step "Папка навыков: $Skills"
New-Item -ItemType Directory -Force $Claude | Out-Null
$isGit = (Test-Path (Join-Path $Skills '.git'))
if ($isGit) {
    Write-Host '    уже git-копия, обновляю (git pull)'
    git -C $Skills pull --ff-only -q
} elseif ((Test-Path $Skills) -and (Get-ChildItem -Force $Skills | Select-Object -First 1)) {
    throw "Папка $Skills не пуста и не связана с GitHub. Перенесите свои навыки в другое место, удалите папку и запустите снова, потом верните навыки в клон."
} else {
    git clone -q $Repo $Skills
    Write-Host '    склонировано'
}

# ---------- 2. Хуки в settings.json ----------
Write-Step "Хуки: $Settings"
if (Test-Path $Settings) {
    $cfg = Get-Content $Settings -Raw -Encoding UTF8 | ConvertFrom-Json
} else {
    $cfg = New-Object PSObject
}
if (-not $cfg.PSObject.Properties['hooks']) { $cfg | Add-Member -NotePropertyName hooks -NotePropertyValue (New-Object PSObject) }

# Добавить хук в событие $evt, если команды $cmd там ещё нет. Возвращает $true, если добавил.
function Add-Hook($evt, $cmd, $timeout, $status) {
    $h = $cfg.hooks
    if (-not $h.PSObject.Properties[$evt]) { $h | Add-Member -NotePropertyName $evt -NotePropertyValue @() }
    foreach ($group in @($h.$evt)) {
        foreach ($x in @($group.hooks)) { if ($x.command -eq $cmd) { return $false } }
    }
    $one = [ordered]@{ type = 'command'; shell = 'bash'; command = $cmd; timeout = $timeout }
    if ($status) { $one.statusMessage = $status }
    $h.$evt = @($h.$evt) + @([pscustomobject]@{ hooks = @([pscustomobject]$one) })
    return $true
}
$added = @()
if (Add-Hook 'SessionStart' $PullCmd 30 'Обновляю навыки с GitHub') { $added += 'SessionStart' }
if (Add-Hook 'Stop' $SyncCmd 60 $null) { $added += 'Stop' }
if (Add-Hook 'SessionEnd' $SyncCmd 60 $null) { $added += 'SessionEnd' }
if ($added.Count) {
    # Копия перед записью: ConvertTo-Json переформатирует файл, и прежний вид должен остаться
    if (Test-Path $Settings) { Copy-Item $Settings "$Settings.bak-$(Get-Date -Format 'yyyyMMdd-HHmmss')" }
    [IO.File]::WriteAllText($Settings, ($cfg | ConvertTo-Json -Depth 32), $Utf8)
    Write-Host "    добавлены: $($added -join ', ')"
} else {
    Write-Host '    все три хука уже на месте'
}

# ---------- 3. Правила в CLAUDE.md ----------
# claude-md-rule.md — список пунктов «- **Заголовок** …» со строками продолжения. Пункт = строка с «- **» и все строки
# до следующей такой. Пункт дописывается, если его заголовка (текста между первыми ** **) ещё нет в CLAUDE.md.
Write-Step "Правила: $ClaudeMd"
$ruleText = [IO.File]::ReadAllText((Join-Path $Skills '_setup\claude-md-rule.md'), $Utf8) -replace "`r`n", "`n"
$rules = @()
foreach ($line in $ruleText.Split("`n")) {
    if ($line -match '^- \*\*') { $rules += $line }
    elseif ($rules.Count -and $line.Trim()) { $rules[-1] += "`n" + $line }
}
$md = if (Test-Path $ClaudeMd) { [IO.File]::ReadAllText($ClaudeMd, $Utf8) } else { "# Общие правила для всех проектов`n" }
$addedRules = @()
foreach ($r in $rules) {
    $title = [regex]::Match($r, '\*\*(.+?)\*\*').Groups[1].Value
    if ($md.Contains("**$title**")) { Write-Host "    уже есть: $title"; continue }
    if (-not $md.EndsWith("`n")) { $md += "`n" }
    $md += $r + "`n"
    $addedRules += $title
}
if ($addedRules.Count) {
    if (Test-Path $ClaudeMd) { Copy-Item $ClaudeMd "$ClaudeMd.bak-$(Get-Date -Format 'yyyyMMdd-HHmmss')" }
    [IO.File]::WriteAllText($ClaudeMd, $md, $Utf8)
    $addedRules | ForEach-Object { Write-Host "    дописано: $_" }
}

Write-Step 'Готово. Хуки заработают в новых сессиях Claude Code.'
Write-Host '    Первый push попросит войти в GitHub (окно Git Credential Manager) — права записи есть только у владельца репозитория.'
