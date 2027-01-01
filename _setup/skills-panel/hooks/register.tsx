// Мод «Навыки»: панель справа от чата со списком личных навыков из ~/.claude/skills
// и навыков открытого проекта из <папка сессии>/.claude/skills (группа «Навыки проекта», первая).
//
// Вид: навыки по группам, каждый навык — плитка со скруглённой рамкой (имя, описание,
// переключатель); число плиток в ряду подбирается по ширине панели.
//
// Что делает:
//  - кнопка с именем навыка вставляет «/<имя> » в поле ввода (ничего не отправляет);
//  - кнопка «авто: вкл/выкл» переключает, может ли агент запускать навык сам.
//    Выключение дописывает в frontmatter SKILL.md строку
//    «disable-model-invocation: true», включение — удаляет её. Других правок файла нет.
//  - панель открывается при старте сессии; закрытую снова открывает команда
//    /skills-panel (имена команд — только латиница, цифры, _ и -).
//
// Файлы: только ЧИТАЕТ SKILL.md навыков из этих двух папок, а ПИШЕТ только по нажатию
// переключателя и только в frontmatter того навыка, чей переключатель нажат.
// Папка ~/.claude/skills — git-копия репозитория навыков, и хук Stop отправляет изменения
// на GitHub: поэтому переключение «авто» через минуту доходит и до других компьютеров.
// Навык проекта лежит в репозитории проекта: его переключение никуда не отправляется само.
// Папки без SKILL.md (например, _setup, где лежит сама панель) в список не попадают.
//
// Обновление: Claude Code запускает этот файл из установленной копии плагина
// (~/.claude/plugins/cache/local-skills/skills-panel/<версия>), git pull её не меняет.
// После правки поднимите version в .claude-plugin/plugin.json и обновите плагин
// (порядок — _setup/NEW-PC.md); список навыков читается при старте сессии.

import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { SkillInfo } from '../types'

const PANE = 'skills-panel'
const TITLE = 'Навыки'

// Тег формы хранимого списка: сменить, если поменяются поля SkillInfo,
// чтобы после перезагрузки мода не читать список старого вида.
const skills = atom({ plugin: 'skills-panel', key: 'skills' } as const, [], {
  shape: 'skills-2',
})
const status = atom({ plugin: 'skills-panel', key: 'status' } as const, '')
// Папка сессии: известна только из события session.start, нужна и при обновлении списка.
const project = atom({ plugin: 'skills-panel', key: 'project' } as const, '')

// Группы панели в порядке показа. Навык, которого здесь нет, попадает в «Прочие»:
// добавили навык в репозиторий — допишите его имя в подходящую группу.
const GROUPS: { title: string; names: string[] }[] = [
  {
    title: 'Электроника и прошивки',
    names: ['datasheet-extract', 'schematic-review', 'firmware-review', 'board-bringup', 'stm32-boards', 'fixed-point'],
  },
  {
    title: 'ПЛИС',
    names: ['fpga-build', 'fpga-testbench', 'verilog-review', 'board-pins', 'logisim'],
  },
  {
    title: 'ПЛК и панели оператора',
    names: ['ispsoft', 'delta-motion', 'diascreen', 'plc-reference', 'codesys', 'omron-cxp'],
  },
  { title: 'Станки и безопасность', names: ['safety-review', 'collision-review', 'hmi-review'] },
  {
    // Чужие программы и железо без исходников: форматы файлов, модули ПЛК B&R, DOS-ПО, бинарники
    title: 'Разбор старых систем',
    names: ['legacy-format-re', 'br-module-re', 'codesys-prg-re', 'dos-emulation', 'reverse-engineer-anything'],
  },
  { title: 'Отладка и тесты', names: ['diagnosing-bugs', 'tdd'] },
  { title: 'Математика и алгоритмы', names: ['math-calc', 'verify-math', 'algorithms'] },
  { title: 'Планирование', names: ['grilling', 'domain-modeling'] },
  {
    title: 'Сессия и документы',
    names: ['save-session', 'retro', 'wait-what', 'wizard', 'writing-for-agents', 'tutorial-part'],
  },
]
const OTHER = 'Прочие'
const PROJECT = 'Навыки проекта'

// Навыки только для macOS: узнаются по окончанию имени папки, поэтому новый навык «…-macos»
// попадает в свою группу сам, без правки GROUPS.
const MACOS = 'macOS'
const isMacos = (name: string): boolean => name.endsWith('-macos')

// Строка, которой навык делается «только ручным».
const DISABLE_LINE = 'disable-model-invocation: true'

// Плитки: наименьшая ширина плитки и зазор между плитками ряда, в символьных ячейках.
const TILE_MIN = 24
const TILE_GAP = 1

/** Обрезает текст до limit символов, ставя «…» на месте отрезанного. */
function shorten(text: string, limit: number): string {
  return text.length > limit ? `${text.slice(0, limit - 1)}…` : text
}

/** Папка с навыками пользователя. USERPROFILE — на Windows, HOME — запасной вариант. */
async function skillsDir($: EngineInterface): Promise<string> {
  const home = (await $.env.get('USERPROFILE')) ?? (await $.env.get('HOME')) ?? ''
  return `${home.replace(/[\\/]+$/, '')}/.claude/skills`
}

/**
 * Делит текст SKILL.md на frontmatter (между первыми двумя строками «---») и остаток.
 * Возвращает undefined, если frontmatter нет — такой файл панель не трогает.
 * Перевод строки (\n или \r\n) берётся из самого файла и сохраняется при записи.
 */
function splitFrontmatter(text: string): { eol: string; head: string[]; rest: string } | undefined {
  const eol = text.includes('\r\n') ? '\r\n' : '\n'
  const lines = text.split(eol)
  if (lines[0]?.trim() !== '---') return undefined
  const end = lines.findIndex((line, i) => i > 0 && line.trim() === '---')
  if (end < 0) return undefined
  return { eol, head: lines.slice(1, end), rest: lines.slice(end).join(eol) }
}

/** Первая фраза описания навыка, без кавычек YAML, не длиннее 90 символов. */
function summaryOf(head: string[]): string {
  const line = head.find(l => l.startsWith('description:')) ?? ''
  const value = line.slice('description:'.length).trim().replace(/^["']|["']$/g, '')
  const first = value.split(/(?<=[.!?])\s/)[0] ?? value
  return first.length > 90 ? `${first.slice(0, 89)}…` : first
}

/** Признак ручного навыка: в frontmatter есть disable-model-invocation: true. */
function isManual(head: string[]): boolean {
  return head.some(l => /^disable-model-invocation:\s*true\s*$/.test(l.trim()))
}

/**
 * ЧИТАЕТ навыки одной папки: <dir>/<навык>/SKILL.md. Папки без SKILL.md или без
 * frontmatter пропускаются, ошибка чтения одного файла не мешает остальным.
 * Если не читается сама папка dir, выбрасывает исключение — решает вызывающий.
 */
async function readSkills($: EngineInterface, dir: string, isProject: boolean): Promise<SkillInfo[]> {
  const entries: Awaited<ReturnType<EngineInterface['fs']['list']>> = await $.fs.list(dir)
  const found: SkillInfo[] = []
  for (const entry of entries) {
    // fs.list помечает папку как 'dir' (а не 'directory').
    if (entry.kind !== 'dir') continue
    const text: string | undefined = await $.fs.read(`${dir}/${entry.name}/SKILL.md`).catch(() => undefined)
    const parts = text === undefined ? undefined : splitFrontmatter(text)
    if (!parts) continue
    found.push({ name: entry.name, summary: summaryOf(parts.head), isAuto: !isManual(parts.head), dir, isProject })
  }
  return found
}

/**
 * ЧИТАЕТ личные навыки и навыки проекта и записывает общий список в состояние панели.
 * Не читается личная папка — путь и ошибка видны в строке состояния. У проекта папки
 * навыков обычно просто нет, поэтому её отсутствие ошибкой не считается.
 */
async function loadSkills($: EngineInterface): Promise<void> {
  const dir = await skillsDir($)
  let found: SkillInfo[] = []
  try {
    found = await readSkills($, dir, false)
  } catch (err) {
    await update($, status, () => `Не читается ${dir}: ${err instanceof Error ? err.message : String(err)}`)
  }
  const root = (await read($, project)).replace(/\\/g, '/').replace(/\/+$/, '')
  const local = `${root}/.claude/skills`
  // Сессия открыта в домашней папке: это те же личные навыки, второй раз их не показываем.
  if (root && local.toLowerCase() !== dir.replace(/\\/g, '/').toLowerCase()) {
    found.push(...(await readSkills($, local, true).catch(() => [])))
  }
  // Порядок: как в GROUPS, затем остальные по алфавиту.
  const order = GROUPS.flatMap(g => g.names)
  const rank = (n: string) => (order.includes(n) ? order.indexOf(n) : order.length)
  found.sort((a, b) => rank(a.name) - rank(b.name) || a.name.localeCompare(b.name))
  await update($, skills, () => found)
}

/**
 * ПИШЕТ frontmatter одного SKILL.md: делает навык автоматическим (убирает строку
 * disable-model-invocation) или ручным (добавляет её в конец frontmatter).
 * Перед записью файл перечитывается, чтобы не затереть правки, сделанные после
 * загрузки списка. Тело навыка не меняется.
 */
async function setAuto($: EngineInterface, { dir, name }: SkillInfo, isAuto: boolean): Promise<void> {
  const path = `${dir}/${name}/SKILL.md`
  const text: string = await $.fs.read(path)
  const parts = splitFrontmatter(text)
  if (!parts) throw new Error(`в ${name}/SKILL.md нет frontmatter`)
  const head = parts.head.filter(l => !/^disable-model-invocation:/.test(l.trim()))
  if (!isAuto) head.push(DISABLE_LINE)
  const next = ['---', ...head].join(parts.eol) + parts.eol + parts.rest
  if (next !== text) await $.fs.write(path, next)
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'skills-panel', description: 'Открыть панель навыков' })
    await update($, project, () => e.cwd)
    await loadSkills($)
    // Не ждём: открытие панели не должно задерживать старт сессии.
    void $.ui.open({ id: PANE, title: TITLE })
    return next(e)
  })

  // Команда открывает панель и перечитывает список навыков с диска.
  on('command.run', { command: 'skills-panel' }, async $ => {
    await loadSkills($)
    await $.ui.open({ id: PANE, title: TITLE })
    return { text: 'Панель навыков открыта.' }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const list = await read($, skills)
    const note = await read($, status)

    // Нажатие на имя: вставить команду в поле ввода, заменив черновик только если он пуст.
    const insert = async (name: string) => {
      const box = await $.prompt.read()
      const text = `/${name} `
      const done = box.text.trim() === ''
        ? await $.prompt.fill({ text })
        : await $.prompt.fill({ text: `${text}`, mode: 'insert' })
      await update($, status, () => (done.isFilled ? `Вставлено: /${name}` : 'Поле ввода сейчас недоступно'))
    }

    // Нажатие на переключатель: записать файл, затем перечитать список с диска.
    const toggle = async (skill: SkillInfo) => {
      try {
        await setAuto($, skill, !skill.isAuto)
        await loadSkills($)
        await update($, status, () =>
          `${skill.name}: ${skill.isAuto ? 'только вручную' : 'агент может запускать сам'}`)
      } catch (err) {
        await update($, status, () => `Ошибка: ${err instanceof Error ? err.message : String(err)}`)
      }
    }

    const refresh = async () => {
      await loadSkills($)
      await update($, status, () => 'Список обновлён')
    }

    // Раскладка по группам; пустые группы не показываются.
    const known = new Set(GROUPS.flatMap(g => g.names))
    const sections = [
      { title: PROJECT, items: list.filter(s => s.isProject) },
      { title: MACOS, items: list.filter(s => !s.isProject && isMacos(s.name)) },
      ...GROUPS.map(g => ({ title: g.title, items: list.filter(s => !s.isProject && g.names.includes(s.name)) })),
      { title: OTHER, items: list.filter(s => !s.isProject && !known.has(s.name) && !isMacos(s.name)) },
    ].filter(s => s.items.length > 0)

    // Ключ плитки: у проекта может быть навык с тем же именем, что и личный, а ключи не должны совпасть.
    const idOf = (s: SkillInfo) => (s.isProject ? `project-${s.name}` : s.name)

    // Плитки: сколько помещается в ряд при ширине не меньше TILE_MIN ячеек и зазоре TILE_GAP.
    // Ширину плитки растягиваем так, чтобы ряд занимал всю ширину панели без остатка.
    const cols = Math.max(TILE_MIN, e.props.bodyColumns)
    const perRow = Math.max(1, Math.floor((cols + TILE_GAP) / (TILE_MIN + TILE_GAP)))
    const tileWidth = Math.floor((cols - TILE_GAP * (perRow - 1)) / perRow)
    // Описание на плитке — не больше двух строк её ширины (рамка и поля занимают 4 ячейки).
    const summaryLimit = Math.max(20, (tileWidth - 4) * 2)

    return (
      <Box flexDirection="column" gap={1}>
        {list.length === 0 && <Text dimColor>Навыков не найдено: ни личных, ни в проекте.</Text>}
        {sections.map(section => (
          <Box key={`group-${section.title}`} flexDirection="column">
            <Text bold>{section.title}</Text>
            <Box flexDirection="row" flexWrap="wrap" columnGap={TILE_GAP} rowGap={0}>
              {section.items.map(skill => (
                // Плитка навыка. Зелёная рамка — агент запускает навык сам, приглушённая — только вручную.
                // alignItems по умолчанию stretch, поэтому плитки одного ряда одной высоты.
                <Box
                  key={`tile-${idOf(skill)}`}
                  flexDirection="column"
                  justifyContent="space-between"
                  width={tileWidth}
                  borderStyle="round"
                  borderColor={skill.isAuto ? 'success' : 'subtle'}
                  paddingX={1}
                >
                  <Button key={`run-${idOf(skill)}`} label={skill.name} onPress={() => insert(skill.name)} />
                  <Text dimColor>{shorten(skill.summary, summaryLimit)}</Text>
                  <Button
                    key={`auto-${idOf(skill)}`}
                    label={skill.isAuto ? 'авто: вкл' : 'авто: выкл'}
                    dimColor={!skill.isAuto}
                    onPress={() => toggle(skill)}
                  />
                </Box>
              ))}
            </Box>
          </Box>
        ))}
        <Box flexDirection="row" justifyContent="space-between" alignItems="center">
          <Text dimColor>{note || 'Имя — вставить команду; «авто» — запуск агентом'}</Text>
          <Button key="refresh" label="Обновить" dimColor onPress={refresh} />
        </Box>
      </Box>
    )
  })
}
