// Контракт состояния мода skills-panel: какие значения он держит в $.state.

/** Один навык из папки ~/.claude/skills, как его видит панель. */
export type SkillInfo = {
  /** Имя папки навыка; оно же команда /<name>. */
  name: string
  /** Первая фраза описания из frontmatter — подсказка под кнопкой. */
  summary: string
  /** true — агент может запускать навык сам (нет disable-model-invocation: true). */
  isAuto: boolean
}

declare module 'claude-code' {
  interface PluginState {
    'skills-panel': {
      /** Навыки в порядке групп панели; перечитываются при открытии и по кнопке. */
      skills: Shaped<SkillInfo[]>
      /** Строка состояния внизу панели: результат последнего действия. */
      status: string
    }
  }
}
