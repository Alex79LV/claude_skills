// Контракт состояния мода skills-panel: какие значения он держит в $.state.

/** Один навык, личный или из открытого проекта, как его видит панель. */
export type SkillInfo = {
  /** Имя папки навыка; оно же команда /<name>. */
  name: string
  /** Первая фраза описания из frontmatter — подсказка под кнопкой. */
  summary: string
  /** true — агент может запускать навык сам (нет disable-model-invocation: true). */
  isAuto: boolean
  /** Папка, в которой лежит папка навыка: туда пишет переключатель «авто». */
  dir: string
  /** true — навык из <проект>/.claude/skills, false — личный. */
  isProject: boolean
}

declare module 'claude-code' {
  interface PluginState {
    'skills-panel': {
      /** Навыки в порядке групп панели; перечитываются при открытии и по кнопке. */
      skills: Shaped<SkillInfo[]>
      /** Строка состояния внизу панели: результат последнего действия. */
      status: string
      /** Папка, в которой открыта сессия; пусто, пока сессия не началась. */
      project: string
    }
  }
}
