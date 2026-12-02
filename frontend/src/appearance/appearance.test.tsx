// @vitest-environment jsdom
// Light or dark: follows the system until the user chooses.

import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'

import { ThemeButton } from './ThemeButton'
import { ThemeProvider } from './ThemeProvider'
import {
  nextPreference,
  readPreference,
  resolveTheme,
  STORAGE_KEY,
  type Preference,
} from './theme'

type Change = (event: { matches: boolean }) => void

let systemDark = false
let listeners: Change[] = []

function setSystem(dark: boolean) {
  systemDark = dark
  act(() => listeners.forEach((listen) => listen({ matches: dark })))
}

beforeEach(() => {
  systemDark = false
  listeners = []
  localStorage.clear()
  document.documentElement.className = ''
  vi.stubGlobal('matchMedia', (query: string) => ({
    media: query,
    get matches() {
      return systemDark
    },
    addEventListener: (_type: string, listen: Change) => listeners.push(listen),
    removeEventListener: (_type: string, listen: Change) => {
      listeners = listeners.filter((other) => other !== listen)
    },
  }))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const isDark = () => document.documentElement.classList.contains('dark')
const button = () => screen.getByRole('button', { name: /^Tema:/ })

function app() {
  render(
    <ThemeProvider>
      <ThemeButton />
    </ThemeProvider>,
  )
}

describe('rules', () => {
  test.each([
    ['system', false, 'light'], ['system', true, 'dark'],
    ['light', true, 'light'], ['dark', false, 'dark'],
  ] as [Preference, boolean, string][])('%s with system dark=%s is %s', (preference, dark, theme) => {
    expect(resolveTheme(preference, dark)).toBe(theme)
  })

  test('the button cycles system, light, dark', () => {
    expect(nextPreference('system')).toBe('light')
    expect(nextPreference('light')).toBe('dark')
    expect(nextPreference('dark')).toBe('system')
  })

  test.each([
    [null, 'system'], ['light', 'light'], ['dark', 'dark'],
    ['purple', 'system'], ['', 'system'],
  ])('a stored %s reads as %s', (stored, expected) => {
    expect(readPreference({ getItem: () => stored })).toBe(expected)
  })

  test('storage that fails or is missing reads as system', () => {
    expect(readPreference(null)).toBe('system')
    expect(
      readPreference({ getItem: () => { throw new Error('blocked') } }),
    ).toBe('system')
  })
})

describe('the app', () => {
  test('starts with the system theme', () => {
    systemDark = true
    app()

    expect(isDark()).toBe(true)
    expect(button().getAttribute('aria-label')).toBe(
      'Tema: sistema. Cambiar a claro.',
    )
  })

  test('follows the system while it is on "sistema"', () => {
    app()
    expect(isDark()).toBe(false)

    setSystem(true)
    expect(isDark()).toBe(true)

    setSystem(false)
    expect(isDark()).toBe(false)
  })

  test('a chosen theme ignores the system and is remembered', () => {
    app()

    fireEvent.click(button()) // light
    setSystem(true)
    expect(isDark()).toBe(false)
    expect(localStorage.getItem(STORAGE_KEY)).toBe('light')

    fireEvent.click(button()) // dark
    setSystem(false)
    expect(isDark()).toBe(true)
    expect(localStorage.getItem(STORAGE_KEY)).toBe('dark')

    fireEvent.click(button()) // back to the system
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull()
    expect(isDark()).toBe(false)
  })

  test('opens with the remembered choice', () => {
    localStorage.setItem(STORAGE_KEY, 'dark')
    app()

    expect(isDark()).toBe(true)
    expect(button().getAttribute('aria-label')).toBe('Tema: oscuro. Cambiar a sistema.')
  })

  test('works when storage is blocked', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('full')
    })
    app()

    fireEvent.click(button())
    fireEvent.click(button())

    expect(isDark()).toBe(true)
  })

  test('the browser bar gets a theme colour', () => {
    app()

    expect(document.querySelector('meta[name="theme-color"]')).not.toBeNull()
  })
})
