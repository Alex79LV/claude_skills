# Установка синхронизации навыков Claude с GitHub на новом компьютере (Windows PowerShell 5.1 и новее).
# Что делает, по шагам:
#   1. Если %USERPROFILE%\.claude\skills ещё не git-копия — клонирует туда https://github.com/Alex79LV/claude_skills.
#      Непустую папку без git не трогает: просит перенести навыки самому.
#   2. Добавляет в %USERPROFILE%\.claude\settings.json хуки: SessionStart (git pull), Stop и SessionEnd
#      (_setup\skills-sync.sh: проверка на секреты, коммит, push) и хуки заметок о сессии _setup\session-notes.py:
#      Stop (в фоне) и PreCompact пишут заметку, SessionStart подкладывает её новой сессии или после сжатия контекста.
#      Нужен python в PATH; без него хуки заметок молча ничего не делают. Уже добавленные хуки повторно не вставляет.
#      Перед записью сохраняет копию settings.json.bak-<дата>.
#   3. Дописывает в %USERPROFILE%\.claude\CLAUDE.md правила из claude-md-rule.md — каждое по отдельности, только те,
#      которых там ещё нет (правило узнаётся по заголовку **…** в начале пункта). Поэтому повторный запуск на уже
#      настроенном ПК добавляет новые правила и не дублирует старые. В правило, которое уже есть, дописывает только
#      недостающие подпункты «  - …» (по началу первой строки); остальной текст правила не меняет.
#      Перед записью сохраняет CLAUDE.md.bak-<дата>.
#   4. Ставит плагин-панель «Навыки» (skills-panel@local-skills) из _setup\skills-panel через Claude Code CLI.
#      Плагин читается прямо из этой папки, поэтому обновляется вместе с git pull. Если каталог local-skills
#      уже указывает на другую папку (старая установка), сначала снимает старую установку. Ключ -NoPanel пропускает шаг.
# ЧИТАЕТ и ПИШЕТ только файлы в %USERPROFILE%\.claude (шаг 4 — через claude plugin). Нужен Git for Windows (git и bash).
# Запуск: powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\skills\_setup\install.ps1"
#   или до клонирования — скачать этот файл и запустить так же.

param(
    # Не ставить панель «Навыки» (шаг 4).
    [switch]$NoPanel
)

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
# Заметки о сессии: save — записать заметку, start — подложить её в контекст. «|| true»: без python хук не шумит.
$NotesSave  = 'python -X utf8 "$HOME/.claude/skills/_setup/session-notes.py" save 2>/dev/null || true'
$NotesStart = 'python -X utf8 "$HOME/.claude/skills/_setup/session-notes.py" start 2>/dev/null || true'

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
# $async — хук идёт в фоне и не задерживает ответ (для Stop с заметкой).
function Add-Hook($evt, $cmd, $timeout, $status, [bool]$async = $false) {
    $h = $cfg.hooks
    if (-not $h.PSObject.Properties[$evt]) { $h | Add-Member -NotePropertyName $evt -NotePropertyValue @() }
    foreach ($group in @($h.$evt)) {
        foreach ($x in @($group.hooks)) { if ($x.command -eq $cmd) { return $false } }
    }
    $one = [ordered]@{ type = 'command'; shell = 'bash'; command = $cmd; timeout = $timeout }
    if ($status) { $one.statusMessage = $status }
    if ($async) { $one.async = $true }
    $h.$evt = @($h.$evt) + @([pscustomobject]@{ hooks = @([pscustomobject]$one) })
    return $true
}
$added = @()
if (Add-Hook 'SessionStart' $PullCmd 30 'Обновляю навыки с GitHub') { $added += 'SessionStart' }
if (Add-Hook 'Stop' $SyncCmd 60 $null) { $added += 'Stop' }
if (Add-Hook 'SessionEnd' $SyncCmd 60 $null) { $added += 'SessionEnd' }
if (Add-Hook 'SessionStart' $NotesStart 15 $null) { $added += 'SessionStart (заметки)' }
if (Add-Hook 'PreCompact' $NotesSave 30 $null) { $added += 'PreCompact (заметки)' }
if (Add-Hook 'Stop' $NotesSave 30 $null $true) { $added += 'Stop (заметки)' }
if ($added.Count) {
    # Копия перед записью: ConvertTo-Json переформатирует файл, и прежний вид должен остаться
    if (Test-Path $Settings) { Copy-Item $Settings "$Settings.bak-$(Get-Date -Format 'yyyyMMdd-HHmmss')" }
    [IO.File]::WriteAllText($Settings, ($cfg | ConvertTo-Json -Depth 32), $Utf8)
    Write-Host "    добавлены: $($added -join ', ')"
} else {
    Write-Host '    все хуки уже на месте'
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
$md = if (Test-Path $ClaudeMd) { [IO.File]::ReadAllText($ClaudeMd, $Utf8) -replace "`r`n", "`n" } else { "# Общие правила для всех проектов`n" }
$addedRules = @()

# Подпункты правила: строки «  - …» с их продолжением («    …»). Возвращает массив строк-подпунктов (с переводами строк).
function Get-SubItems([string]$text) {
    $items = @()
    foreach ($l in $text.Split("`n")) {
        if ($l -match '^  - ') { $items += $l }
        elseif ($items.Count -and $l -match '^    \S') { $items[-1] += "`n" + $l }
    }
    return ,$items
}
# Ключ подпункта для сравнения: первые 50 знаков первой строки без отступа. Подпункт с изменённым началом
# считается новым и будет дописан рядом со старым — тогда старый нужно убрать вручную.
function Get-SubKey([string]$item) {
    $first = $item.Split("`n")[0].Trim()
    return $first.Substring(0, [Math]::Min(50, $first.Length))
}

# Дописать в уже существующее правило $title подпункты из $r, которых в CLAUDE.md ещё нет. Остальной текст
# правила (в т. ч. факты этого ПК, дописанные на месте) не меняется. Новый подпункт ставится перед тем
# подпунктом, что идёт за ним в claude-md-rule.md, если такой есть в CLAUDE.md, иначе — в конец правила.
# ЧИТАЕТ и ПИШЕТ $script:md (текст в памяти). Возвращает число дописанных подпунктов.
function Add-MissingSubItems([string]$title, [string]$r) {
    $lines = [System.Collections.Generic.List[string]]($script:md.Split("`n"))
    $start = -1
    for ($i = 0; $i -lt $lines.Count; $i++) { if ($lines[$i].StartsWith("- **$title**")) { $start = $i; break } }
    if ($start -lt 0) { return 0 }   # заголовок есть, но не в начале пункта — не трогаем
    $end = $start + 1                # конец правила: первая пустая строка или строка без отступа
    while ($end -lt $lines.Count -and $lines[$end] -match '^\s+\S') { $end++ }
    $have = Get-SubItems (($lines.GetRange($start, $end - $start)) -join "`n")
    $haveKeys = @($have | ForEach-Object { Get-SubKey $_ })
    $want = Get-SubItems $r
    $n = 0
    for ($k = $want.Count - 1; $k -ge 0; $k--) {   # с конца: так «следующий» подпункт уже на месте
        $key = Get-SubKey $want[$k]
        if ($haveKeys -contains $key) { continue }
        $at = $end
        if ($k + 1 -lt $want.Count) {
            $nextKey = Get-SubKey $want[$k + 1]
            for ($i = $start + 1; $i -lt $end; $i++) {
                if ($lines[$i] -match '^  - ' -and (Get-SubKey $lines[$i]) -eq $nextKey) { $at = $i; break }
            }
        }
        $new = $want[$k].Split("`n")
        $lines.InsertRange($at, [string[]]$new)
        $end += $new.Count
        $haveKeys += $key
        $n++
    }
    if ($n) { $script:md = $lines -join "`n" }
    return $n
}

foreach ($r in $rules) {
    $title = [regex]::Match($r, '\*\*(.+?)\*\*').Groups[1].Value
    if ($md.Contains("**$title**")) {
        $n = Add-MissingSubItems $title $r
        if ($n) { $addedRules += "$title (подпунктов: $n)" } else { Write-Host "    уже есть: $title" }
        continue
    }
    if (-not $md.EndsWith("`n")) { $md += "`n" }
    $md += $r + "`n"
    $addedRules += $title
}
if ($addedRules.Count) {
    if (Test-Path $ClaudeMd) { Copy-Item $ClaudeMd "$ClaudeMd.bak-$(Get-Date -Format 'yyyyMMdd-HHmmss')" }
    [IO.File]::WriteAllText($ClaudeMd, $md, $Utf8)
    $addedRules | ForEach-Object { Write-Host "    дописано: $_" }
}

# ---------- 4. Панель «Навыки» ----------
# Ищет claude.exe: в PATH, затем у установщика Claude Code (~\.local\bin), затем самый новый из встроенных
# в приложение Claude (%LOCALAPPDATA%\Claude-Data\...\claude-code\...). Возвращает путь или $null.
function Find-ClaudeCli {
    $cmd = Get-Command claude -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $local = Join-Path $env:USERPROFILE '.local\bin\claude.exe'
    if (Test-Path $local) { return $local }
    $root = Join-Path $env:LOCALAPPDATA 'Claude-Data'
    if (-not (Test-Path $root)) { return $null }
    $found = Get-ChildItem $root -Recurse -Filter claude.exe -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -match '\\claude-code\\' } |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($found) { return $found.FullName }
    return $null
}

$Panel = Join-Path $Skills '_setup\skills-panel'
if (-not $NoPanel) {
    Write-Step "Панель «Навыки»: $Panel"
    $cli = Find-ClaudeCli
    if (-not $cli) {
        Write-Host '    Claude Code CLI не найден. Поставьте панель в приложении: + у поля ввода → Plugins →'
        Write-Host "    Add marketplace → $Panel → Add plugin."
    } else {
        # Куда сейчас указывает каталог local-skills. Settings перечитываем: шаг 2 мог его переписать.
        $old = $null
        if (Test-Path $Settings) {
            $now = Get-Content $Settings -Raw -Encoding UTF8 | ConvertFrom-Json
            $m = $now.PSObject.Properties['extraKnownMarketplaces']
            if ($m -and $m.Value.PSObject.Properties['local-skills']) { $old = $m.Value.'local-skills'.source.path }
        }
        if ($old -and ([IO.Path]::GetFullPath($old).TrimEnd('\') -ne [IO.Path]::GetFullPath($Panel).TrimEnd('\'))) {
            # Старая установка из другой папки: CLI считает плагин уже установленным и не сменит путь сам.
            Write-Host "    снимаю прежнюю установку из $old"
            & $cli plugin uninstall skills-panel@local-skills --scope user | Out-Null
            & $cli plugin marketplace remove local-skills | Out-Null
        }
        & $cli plugin install skills-panel --marketplace $Panel --scope user
        if ($LASTEXITCODE -ne 0) { Write-Warning "    claude plugin install вернул код $LASTEXITCODE — панель не поставлена" }
    }
}

Write-Step 'Готово. Хуки, правила и панель заработают в новых сессиях Claude Code.'
Write-Host '    Первый push попросит войти в GitHub (окно Git Credential Manager) — права записи есть только у владельца репозитория.'
