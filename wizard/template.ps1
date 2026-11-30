# Мастер (wizard) пошагово проводит человека через ручную процедуру.
# Создан навыком /wizard.
#
# Всё выше метки «ЭТАПЫ» — библиотека мастера: её не правят вручную.
# Автор мастера пишет только этапы ниже метки.
#
# Запуск (Windows PowerShell 5.1 или PowerShell 7):
#   powershell -ExecutionPolicy Bypass -File .\setup-wizard.ps1
# Файл в UTF-8 с BOM: без BOM Windows PowerShell 5.1 неверно читает кириллицу.
# Остановить можно в любой момент через Ctrl+C и запустить снова: значения,
# уже записанные в .env, мастер предложит оставить.

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

# ──────────────────────────────────────────────────────────────────────────
# Библиотека мастера: единый удобный интерфейс, одинаковый во всех мастерах.
# ──────────────────────────────────────────────────────────────────────────

# Автор задаёт число этапов в начале раздела ЭТАПЫ.
$script:TotalStages = 0

$script:StageIndex = 0
# Файл с переменными окружения; можно переопределить переменной ENV_FILE.
$script:EnvFile = if ($env:ENV_FILE) { $env:ENV_FILE } else { '.env' }
$script:WrittenEnv = New-Object System.Collections.Generic.List[string]     # ключи, записанные в .env за этот запуск
$script:WrittenSecret = New-Object System.Collections.Generic.List[string]  # секреты GitHub, заданные за этот запуск
$script:Skipped = New-Object System.Collections.Generic.List[string]        # что не удалось сделать (например, нет gh)

function Clear-WizardScreen {
    # Очищает экран, чтобы был виден только текущий шаг.
    # Ничего не делает, если вывод перенаправлен в файл: тогда журнал остаётся читаемым.
    if (-not [Console]::IsOutputRedirected) { Clear-Host }
}

function Pause-Wizard {
    # Ждёт, пока человек выполнит ручную часть и нажмёт Enter.
    param([string]$Message = 'Нажмите Enter, чтобы продолжить')
    Write-Host "  $Message " -ForegroundColor DarkGray -NoNewline
    [void](Read-Host)
}

function Show-Banner {
    # Начальный экран: что делает мастер и сколько в нём этапов.
    param([Parameter(Mandatory)][string]$Title)
    Clear-WizardScreen
    Write-Host ""
    Write-Host "  $Title" -ForegroundColor Cyan
    Write-Host "  Этапов: $script:TotalStages" -ForegroundColor DarkGray
    Write-Host ""
    Write-Host "  Браузером управляете вы; мастер говорит, что именно сделать," -ForegroundColor DarkGray
    Write-Host "  и записывает скопированные вами значения. Ctrl+C останавливает его," -ForegroundColor DarkGray
    Write-Host "  а при повторном запуске уже сохранённые значения можно оставить." -ForegroundColor DarkGray
    Pause-Wizard 'Готовы начать? [Enter]'
}

function Start-Stage {
    # Очищает экран, объявляет этап и показывает прогресс «Этап N/M».
    param([Parameter(Mandatory)][string]$Name)
    Clear-WizardScreen
    $script:StageIndex++
    Write-Host ""
    Write-Host ("▸ Этап {0}/{1} · {2}" -f $script:StageIndex, $script:TotalStages, $Name) -ForegroundColor Cyan
}

function Write-Say {
    # Обычная строка с пояснением.
    param([Parameter(Mandatory)][string]$Text)
    Write-Host "  $Text"
}

function Write-Step {
    # Действие, которое человек выполняет сам (в браузере, на устройстве).
    param([Parameter(Mandatory)][string]$Text)
    Write-Host "  • " -ForegroundColor Cyan -NoNewline
    Write-Host $Text
}

function Write-Note {
    # Второстепенная подсказка, выводится приглушённым цветом.
    param([Parameter(Mandatory)][string]$Text)
    Write-Host "  $Text" -ForegroundColor DarkGray
}

function Write-Warn {
    # Предупреждение: что-то пошло не так, но мастер продолжает.
    param([Parameter(Mandatory)][string]$Text)
    Write-Host "  ⚠ $Text" -ForegroundColor Yellow
}

function Open-Url {
    # Открывает адрес в браузере по умолчанию.
    # Если открыть не удалось — предупреждает и просит открыть вручную.
    param([Parameter(Mandatory)][string]$Url)
    Write-Host "  ↗ открываю " -ForegroundColor Green -NoNewline
    Write-Host $Url
    try { Start-Process $Url } catch { Write-Warn "не удалось открыть браузер, откройте вручную: $Url" }
}

function Confirm-Wizard {
    # Вопрос «да/нет», по умолчанию «нет». Возвращает $true только на ответ «y» или «д».
    # Ставится перед каждым необратимым действием.
    param([Parameter(Mandatory)][string]$Question)
    Write-Host "  ? $Question [y/N] " -ForegroundColor Yellow -NoNewline
    $reply = Read-Host
    return ($reply -match '^\s*[YyДд]')
}

function Get-ExistingEnvValue {
    # ЧИТАЕТ текущее значение ключа из .env (последнюю строку KEY=...).
    # Снимает одинарные кавычки, которые ставит Set-EnvValue, и простые двойные.
    # Возвращает $null, если файла или ключа нет, или если значение в двойных
    # кавычках содержит \, $ или " — такое безопасно не разобрать, лучше спросить заново.
    param([Parameter(Mandatory)][string]$Key)
    if (-not (Test-Path -LiteralPath $script:EnvFile -PathType Leaf)) { return $null }
    $prefix = "$Key="
    $line = Get-Content -LiteralPath $script:EnvFile -Encoding UTF8 |
        Where-Object { $_.StartsWith($prefix) } | Select-Object -Last 1
    if ($null -eq $line) { return $null }
    $value = $line.Substring($prefix.Length)
    if ($value.Length -ge 2 -and $value.StartsWith("'") -and $value.EndsWith("'")) {
        # Обратное преобразование к экранированию '\'' из Set-EnvValue.
        return $value.Substring(1, $value.Length - 2).Replace("'\''", "'")
    }
    if ($value.Length -ge 2 -and $value.StartsWith('"') -and $value.EndsWith('"')) {
        $inner = $value.Substring(1, $value.Length - 2)
        if ($inner -match '[\\$"]') { return $null }
        return $inner
    }
    return $value
}

function Read-WizardValue {
    # Спрашивает видимое (несекретное) значение и возвращает его.
    # При повторном запуске предлагает значение из .env: пустой Enter оставляет его.
    # Пример: $Url = Read-WizardValue 'API_URL' 'Вставьте адрес API:'
    param(
        [Parameter(Mandatory)][string]$Key,
        [Parameter(Mandatory)][string]$Prompt
    )
    $current = Get-ExistingEnvValue $Key
    Write-Host "  $Prompt " -NoNewline
    if ($current) { Write-Host '[Enter — оставить текущее] ' -ForegroundColor DarkGray -NoNewline }
    $answer = Read-Host
    if ([string]::IsNullOrEmpty($answer) -and $current) { return $current }
    return $answer
}

function Read-WizardSecret {
    # То же, что Read-WizardValue, но ввод скрыт (секреты, ключи, токены).
    # Значение превращается в обычную строку только в памяти этого процесса.
    param(
        [Parameter(Mandatory)][string]$Key,
        [Parameter(Mandatory)][string]$Prompt
    )
    $current = Get-ExistingEnvValue $Key
    Write-Host "  $Prompt " -NoNewline
    if ($current) { Write-Host '[Enter — оставить текущее] ' -ForegroundColor DarkGray -NoNewline }
    $secure = Read-Host -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $answer = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
    if ([string]::IsNullOrEmpty($answer) -and $current) { return $current }
    return $answer
}

function Set-EnvValue {
    # ПИШЕТ KEY='VALUE' в .env: заменяет прежнюю строку с этим ключом или добавляет новую.
    # Повторный вызов с тем же значением ничего не меняет (идемпотентно).
    # Новый .env создаётся с доступом только для текущего пользователя (аналог chmod 600).
    # Файл пишется в UTF-8 без BOM: многие читатели .env не понимают BOM.
    # Одинарная кавычка в значении экранируется как '\'' (тот же формат, что у bash-версии).
    param(
        [Parameter(Mandatory)][string]$Key,
        [Parameter(Mandatory)][AllowEmptyString()][string]$Value
    )
    $path = $script:EnvFile
    $isNew = -not (Test-Path -LiteralPath $path)
    $prefix = "$Key="
    $lines = @()
    if (-not $isNew) {
        $lines = @(Get-Content -LiteralPath $path -Encoding UTF8 | Where-Object { -not $_.StartsWith($prefix) })
    }
    $lines += ("{0}='{1}'" -f $Key, $Value.Replace("'", "'\''"))
    # Combine, а не Join-Path: при абсолютном ENV_FILE он берёт путь как есть.
    $full = [IO.Path]::GetFullPath([IO.Path]::Combine((Get-Location).ProviderPath, $path))
    [IO.File]::WriteAllText($full, (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding $false))
    if ($isNew) {
        # Убрать унаследованные права и оставить полный доступ только владельцу.
        $who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        & icacls.exe $full /inheritance:r /grant:r "${who}:F" | Out-Null
        if ($LASTEXITCODE -ne 0) { Write-Warn "не удалось ограничить доступ к $path" }
    }
    if (-not $script:WrittenEnv.Contains($Key)) { $script:WrittenEnv.Add($Key) }
    Write-Host "  ✓ записано " -ForegroundColor Green -NoNewline
    Write-Host "$Key → $path"
}

function Invoke-Gh {
    # Запускает gh с аргументами и возвращает код выхода; вывод gh скрыт.
    # Если задан -InputText, передаёт его в stdin без перевода строки в конце:
    # так секрет не попадает в командную строку (её видно в списке процессов).
    # Запуск через Process, а не напрямую: в PowerShell 5.1 перенаправление stderr
    # внешней программы при ErrorActionPreference=Stop превращается в исключение.
    param(
        [Parameter(Mandatory)][string[]]$Arguments,
        [string]$InputText
    )
    $psi = New-Object Diagnostics.ProcessStartInfo
    $psi.FileName = 'gh'
    # Каждый аргумент в кавычках; внутренние кавычки экранируются.
    $psi.Arguments = ($Arguments | ForEach-Object { '"' + ($_ -replace '"', '\"') + '"' }) -join ' '
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $proc = [Diagnostics.Process]::Start($psi)
    if ($PSBoundParameters.ContainsKey('InputText')) {
        $writer = New-Object IO.StreamWriter($proc.StandardInput.BaseStream, (New-Object Text.UTF8Encoding $false))
        $writer.Write($InputText)
        $writer.Close()
    } else {
        $proc.StandardInput.Close()
    }
    # Читаем вывод асинхронно, чтобы gh не завис на заполненном буфере.
    $outTask = $proc.StandardOutput.ReadToEndAsync()
    $errTask = $proc.StandardError.ReadToEndAsync()
    $proc.WaitForExit()
    [void]$outTask.Result; [void]$errTask.Result
    return $proc.ExitCode
}

function Test-GhReady {
    # Проверяет, что gh установлен и выполнен вход (gh auth status). Только ЧИТАЕТ.
    if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { return $false }
    return ((Invoke-Gh @('auth', 'status')) -eq 0)
}

function Set-GhSecret {
    # ПИШЕТ секрет GitHub Actions в репозиторий текущей папки (gh secret set).
    # Если gh нет или вход не выполнен — предупреждает и вносит в список «сделать вручную».
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Value
    )
    if ((Test-GhReady) -and ((Invoke-Gh @('secret', 'set', $Name) -InputText $Value) -eq 0)) {
        $script:WrittenSecret.Add($Name)
        Write-Host "  ✓ задан " -ForegroundColor Green -NoNewline
        Write-Host "секрет GitHub $Name"
        return
    }
    $script:Skipped.Add("секрет GitHub $Name (задайте вручную: gh secret set $Name)")
    Write-Warn "секрет GitHub $Name пропущен: gh не готов; задайте позже"
}

function Set-GhVariable {
    # ПИШЕТ несекретную переменную GitHub Actions (gh variable set).
    # Если gh не готов — предупреждает и вносит в список «сделать вручную».
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Value
    )
    if ((Test-GhReady) -and ((Invoke-Gh @('variable', 'set', $Name, '--body', $Value)) -eq 0)) {
        Write-Host "  ✓ задана " -ForegroundColor Green -NoNewline
        Write-Host "переменная GitHub $Name"
        return
    }
    $script:Skipped.Add("переменная GitHub $Name")
    Write-Warn "переменная GitHub $Name пропущена: gh не готов; задайте позже"
}

function Complete-Wizard {
    # Итоговый экран: что записано в .env, какие секреты заданы, что осталось сделать вручную.
    Clear-WizardScreen
    Write-Host ""
    Write-Host "  ✓ Настройка завершена" -ForegroundColor Green
    if ($script:WrittenEnv.Count) {
        Write-Note ("записано значений в {0}: {1} ({2})" -f $script:EnvFile, $script:WrittenEnv.Count, ($script:WrittenEnv -join ', '))
    }
    if ($script:WrittenSecret.Count) {
        Write-Note ("задано секретов GitHub: {0} ({1})" -f $script:WrittenSecret.Count, ($script:WrittenSecret -join ', '))
    }
    if ($script:Skipped.Count) {
        Write-Host ""
        Write-Warn 'осталось сделать вручную:'
        foreach ($item in $script:Skipped) { Write-Note "  - $item" }
    }
    Write-Host ""
}

# ──────────────────────────────────────────────────────────────────────────
# ЭТАПЫ: этот раздел пишет автор мастера. Один Start-Stage на каждый шаг человека.
# Замените пример ниже. Задайте $script:TotalStages по числу написанных этапов.
# Все этапы — внутри Invoke-Wizard, последнюю строку файла не менять.
# ──────────────────────────────────────────────────────────────────────────

function Invoke-Wizard {

$script:TotalStages = 1

Show-Banner 'Настройка Stripe'

# ── Пример этапа: замените своими шагами ──────────────────────────────────
Start-Stage 'Stripe: ключи API'
Write-Say 'Возьмём тестовые ключи Stripe и сохраним их для локальной разработки и CI.'
Open-Url 'https://dashboard.stripe.com/test/apikeys'
Write-Step 'На странице API keys скопируйте Publishable key (начинается с pk_test_).'
$publishable = Read-WizardValue 'STRIPE_PUBLISHABLE_KEY' 'Вставьте publishable key:'
Write-Step "Нажмите 'Reveal test key' в строке Secret key и скопируйте ключ."
$secret = Read-WizardSecret 'STRIPE_SECRET_KEY' 'Вставьте secret key:'
Set-EnvValue 'STRIPE_PUBLISHABLE_KEY' $publishable
Set-EnvValue 'STRIPE_SECRET_KEY' $secret
Set-GhSecret 'STRIPE_SECRET_KEY' $secret   # этот ключ нужен CI
# ──────────────────────────────────────────────────────────────────────────

Complete-Wizard
}

Invoke-Wizard @args
