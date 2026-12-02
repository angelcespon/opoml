// index.html decides the theme before React exists, with the same rule as
// src/appearance/theme.ts. This keeps the two in step.

import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

import { expect, test } from 'vitest'

import { DARK_QUERY, STORAGE_KEY } from './appearance/theme.ts'

const html = readFileSync(
  fileURLToPath(new URL('../index.html', import.meta.url)),
  'utf8',
)

test('applies the saved theme before the page paints, with the same key', () => {
  expect(html).toContain(`getItem('${STORAGE_KEY}')`)
  expect(html).toContain("saved === 'dark'")
  expect(html).toContain("saved !== 'light'")
  expect(html).toContain(DARK_QUERY)
})

test('tells the browser both themes exist', () => {
  expect(html).toContain('<meta name="color-scheme" content="light dark" />')
})

test('has a language and a title', () => {
  expect(html).toContain('<html lang="es">')
  expect(html).toContain('<title>OpoML</title>')
})
