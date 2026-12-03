import { describe, expect, it } from 'vitest'

import { shouldIgnoreClose } from './picker-field-state'

describe('shouldIgnoreClose', () => {
  it('点输入框本身（outside-press、目标在输入框里）不关', () => {
    expect(shouldIgnoreClose(false, 'outside-press', true)).toBe(true)
  })

  it('焦点在输入框里按 Esc 照样关（keydown 的 target 就是输入框）', () => {
    expect(shouldIgnoreClose(false, 'escape-key', true)).toBe(false)
  })

  it('真的点在外面要关', () => {
    expect(shouldIgnoreClose(false, 'outside-press', false)).toBe(false)
  })

  it('打开从来不拦', () => {
    expect(shouldIgnoreClose(true, 'outside-press', true)).toBe(false)
  })
})
