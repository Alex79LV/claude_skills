// Тесты панели навыков. Файловая система и окружение подставные: хуки ниже
// отвечают за движок на вызовы $.env.get, $.fs.list/read/write, $.prompt.*.
import { expect, test } from 'claude-code/testing'

const PANE = {
  plugin: 'skills-panel',
  component: 'Pane',
  requestId: 'skills-panel',
  props: {
    title: 'Навыки',
    isFocused: false,
    bodyColumns: 50,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 40 },
    view: {},
  },
} as const

// Ветка macos: пути в виде macOS. Путь с буквой диска здесь не абсолютный, и движок дописал бы к нему текущую папку.
const ROOT = '/Users/u/.claude/skills'

/**
 * Поднимает подставную папку навыков: files — путь -> текст SKILL.md.
 * Возвращает объект files, который меняется при каждом $.fs.write мода.
 */
function fakeSkills(on: any, files: Record<string, string>) {
  on('env.get', (_: unknown, e: { name: string }) => ({ value: e.name === 'HOME' ? '/Users/u' : undefined }))
  on('fs.list', (_: unknown, e: { path: string }) => ({
    value: Object.keys(files).filter(path => path.startsWith(`${e.path.replace(/\\/g, '/')}/`)).map(path => ({
      name: path.split('/').at(-2), kind: 'dir', size: 0, mtimeMs: 0, isLink: false,
    })),
  }))
  // Движок отдаёт пути в виде Windows (обратные косые черты): приводим к виду ключей.
  const norm = (path: string) => path.replace(/\\/g, '/')
  on('fs.read', (_: unknown, e: { path: string }) => {
    if (!(norm(e.path) in files)) throw new Error('ENOENT')
    return { value: files[norm(e.path)] }
  })
  on('fs.write', (_: unknown, e: { path: string; text: string }) => {
    files[norm(e.path)] = e.text
    return { value: undefined }
  })
  on('command.register', (_: unknown, e: { name: string }) => ({ value: { command: e.name } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.start', (_: unknown, e: { cwd: string }) => ({ cwd: e.cwd }))
  return files
}

const auto = '---\r\nname: tdd\r\ndescription: Разработка через тесты. Ещё текст.\r\n---\r\n\r\n# Тело\r\n'
const manual = '---\nname: retro\ndescription: "Ретроспектива сессии."\ndisable-model-invocation: true\n---\nТело\n'

test('навыки разложены по группам, видны описание и состояние «авто»', async ($, on) => {
  fakeSkills(on, { [`${ROOT}/tdd/SKILL.md`]: auto, [`${ROOT}/retro/SKILL.md`]: manual })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await ui.find({ type: 'Text', text: /^Отладка и тесты$/ }))?.text).toBe('Отладка и тесты')
  expect((await ui.find({ type: 'Text', text: /Разработка через тесты\./ }))?.text).toBe('Разработка через тесты.')
  expect((await ui.find({ type: 'Button', key: 'auto-tdd' }))?.text).toBe('авто: вкл')
  expect((await ui.find({ type: 'Button', key: 'auto-retro' }))?.text).toBe('авто: выкл')
  await ui.unmount()
})

test('плитки: длинное описание обрезается, на узкой панели плитки остаются на месте', async ($, on) => {
  // Описание длиннее двух строк плитки: на плитке оно должно кончаться многоточием.
  const long = `---\nname: grilling\ndescription: ${'Очень длинное описание навыка без точки '.repeat(4)}\n---\n`
  fakeSkills(on, { [`${ROOT}/grilling/SKILL.md`]: long, [`${ROOT}/tdd/SKILL.md`]: auto })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  // Ширина 50: две плитки по 24 ячейки, на описание (24 − 4) × 2 = 40 символов.
  const wide = await $.ui.mount({ ...PANE, surface: 'desktop' })
  const text = (await wide.find({ type: 'Text', text: /^Очень длинное/ }))?.text ?? ''
  expect(text.length).toBe(40)
  expect(text.endsWith('…')).toBe(true)
  await wide.unmount()

  // Ширина 20 — уже наименьшей плитки: одна плитка в ряд, кнопки на месте.
  const narrow = await $.ui.mount({ ...PANE, surface: 'desktop', props: { ...PANE.props, bodyColumns: 20 } })
  expect((await narrow.find({ type: 'Button', key: 'run-tdd' }))?.text).toBe('tdd')
  expect((await narrow.find({ type: 'Button', key: 'auto-grilling' }))?.text).toBe('авто: вкл')
  await narrow.unmount()
})

test('переключатель меняет только frontmatter и сохраняет переводы строк', async ($, on) => {
  const files = fakeSkills(on, { [`${ROOT}/tdd/SKILL.md`]: auto, [`${ROOT}/retro/SKILL.md`]: manual })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })

  // tdd: вкл -> выкл, строка добавляется в конец frontmatter, \r\n сохраняется.
  await ui.press({ key: 'auto-tdd' })
  expect(files[`${ROOT}/tdd/SKILL.md`]).toBe(
    '---\r\nname: tdd\r\ndescription: Разработка через тесты. Ещё текст.\r\ndisable-model-invocation: true\r\n---\r\n\r\n# Тело\r\n')

  // retro: выкл -> вкл, строка убирается, тело не трогается.
  await ui.press({ key: 'auto-retro' })
  expect(files[`${ROOT}/retro/SKILL.md`]).toBe('---\nname: retro\ndescription: "Ретроспектива сессии."\n---\nТело\n')

  // Двойное переключение возвращает исходный файл байт в байт.
  await ui.press({ key: 'auto-tdd' })
  expect(files[`${ROOT}/tdd/SKILL.md`]).toBe(auto)
  await ui.unmount()
})

test('навыки проекта — своя группа; переключатель пишет в папку проекта, а не в личную', async ($, on) => {
  const TEAM = '/work/demo/.claude/skills'
  // Одно имя в обеих папках: личный навык при переключении проектного не должен измениться.
  const files = fakeSkills(on, { [`${ROOT}/tdd/SKILL.md`]: auto, [`${TEAM}/tdd/SKILL.md`]: auto })
  await $.session.start({ cwd: '/work/demo', surface: 'desktop', isInteractive: true })

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await ui.find({ type: 'Text', text: /^Навыки проекта$/ }))?.text).toBe('Навыки проекта')
  await ui.press({ key: 'auto-project-tdd' })
  expect(files[`${TEAM}/tdd/SKILL.md`]).toContain('disable-model-invocation: true')
  expect(files[`${ROOT}/tdd/SKILL.md`]).toBe(auto)
  expect((await ui.find({ type: 'Button', key: 'auto-tdd' }))?.text).toBe('авто: вкл')
  await ui.unmount()
})

test('навыки «…-macos» — в группе macOS, а не в «Прочих»', async ($, on) => {
  fakeSkills(on, { [`${ROOT}/local-llm-macos/SKILL.md`]: auto, [`${ROOT}/tdd/SKILL.md`]: auto })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await ui.find({ type: 'Text', text: /^macOS$/ }))?.text).toBe('macOS')
  expect((await ui.find({ type: 'Button', key: 'run-local-llm-macos' }))?.text).toBe('local-llm-macos')
  expect(await ui.find({ type: 'Text', text: /^Прочие$/ })).toBeUndefined()
  await ui.unmount()
})

test('кнопка с именем вставляет команду в пустое поле ввода', async ($, on) => {
  fakeSkills(on, { [`${ROOT}/tdd/SKILL.md`]: auto })
  const filled: { text: string; mode?: string }[] = []
  on('prompt.read', () => ({ value: { text: '', cursor: 0 } }))
  on('prompt.fill', (_: unknown, e: { text: string; mode?: string }) => {
    filled.push({ text: e.text, mode: e.mode })
    return { isFilled: true, text: e.text, cursor: e.text.length }
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'run-tdd' })
  expect(filled[0]?.text).toBe('/tdd ')
  expect((await ui.find({ type: 'Text', text: /Вставлено/ }))?.text).toBe('Вставлено: /tdd')
  await ui.unmount()
})
