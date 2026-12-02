// The design system rules: every style comes from the theme tokens, and every
// text colour is readable on its background (WCAG 4.5:1, 3:1 for controls).

import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { describe, expect, test } from 'vitest'

const SRC = fileURLToPath(new URL('.', import.meta.url))
const theme = readFileSync(join(SRC, 'theme.css'), 'utf8')

function tokens(selector: string): Record<string, string> {
  const block = theme.split(`\n${selector} {`)[1].split('\n}')[0]

  return Object.fromEntries(
    [...block.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6});/g)].map((match) => [
      match[1],
      match[2],
    ]),
  )
}

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((start) => {
    const channel = parseInt(hex.slice(start, start + 2), 16) / 255

    return channel <= 0.04045
      ? channel / 12.92
      : ((channel + 0.055) / 1.055) ** 2.4
  })

  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x)

  return (light + 0.05) / (dark + 0.05)
}

// [text, surface]
const TEXT_PAIRS = [
  ['foreground', 'background'],
  ['foreground', 'card'],
  ['foreground', 'muted'],
  ['muted-foreground', 'background'],
  ['muted-foreground', 'card'],
  ['muted-foreground', 'muted'],
  ['primary-foreground', 'primary'],
  ['secondary-foreground', 'secondary'],
  ['accent-foreground', 'accent'],
  ['primary', 'card'],
  ['success-foreground', 'success'],
  ['success', 'success-soft'],
  ['success', 'card'],
  ['foreground', 'success-soft'],
  ['destructive-foreground', 'destructive'],
  ['destructive', 'destructive-soft'],
  ['destructive', 'card'],
  ['destructive', 'background'],
  ['foreground', 'destructive-soft'],
  ['warning-foreground', 'warning'],
  ['warning', 'warning-soft'],
]

// Borders of inputs and the focus ring must be seen too.
const CONTROL_PAIRS = [
  ['input', 'card'],
  ['input', 'background'],
  ['ring', 'card'],
  ['ring', 'background'],
]

describe.each([':root', '.dark'])('contrast in %s', (selector) => {
  const colors = tokens(selector)

  test.each(TEXT_PAIRS)('%s on %s is readable', (text, surface) => {
    expect(contrast(colors[text], colors[surface])).toBeGreaterThanOrEqual(4.5)
  })

  test.each(CONTROL_PAIRS)('%s on %s is visible', (control, surface) => {
    expect(contrast(colors[control], colors[surface])).toBeGreaterThanOrEqual(3)
  })
})

const LITERALS: [string, RegExp][] = [
  ['a hex colour', /#[0-9a-fA-F]{3,8}\b/],
  ['a colour function', /\b(rgba?|hsla?|oklch|color-mix)\(/],
  [
    'a Tailwind palette colour',
    /\b(bg|text|border|ring|fill|stroke|divide|outline|from|to)-(white|black|(slate|gray|zinc|neutral|stone|red|orange|amber|yellow|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|pink|rose)-\d+)\b/,
  ],
  ['a literal size', /\[[^\]]*\d(px|rem|em|ms)\b[^\]]*\]/],
  ['an inline colour or size', /style=\{\{[^}]*(color|font|padding|margin)/i],
]

const components = readdirSync(SRC, { recursive: true, encoding: 'utf8' })
  .filter((file) => file.endsWith('.tsx'))

test('there are components to check', () => {
  expect(components.length).toBeGreaterThan(5)
})

// Dimming with opacity breaks the contrast of whatever it covers: disabled
// controls use the muted colours, whose contrast is checked above.
test.each(components)('%s never dims disabled text', (file) => {
  const code = readFileSync(join(SRC, file), 'utf8')

  expect(code.match(/disabled[\w=\]-]*:opacity-\d+/)?.[0]).toBeUndefined()
})

test('disabled buttons use the readable muted colour', () => {
  const button = readFileSync(join(SRC, 'components/ui/button.tsx'), 'utf8')

  expect(button).toContain('disabled:bg-muted disabled:text-muted-foreground')
})

// Two class names stuck together ("py-1text-base") are silently ignored by
// Tailwind: neither the build nor the browser complains.
test.each(components)('%s has no glued class names', (file) => {
  const code = readFileSync(join(SRC, file), 'utf8')
  const glued = /[a-z0-9\])](rounded|text|data|focus-visible|bg|ring|hover|disabled|dark|py|px|gap|aria|transition)[-:][\w-]/
  const strings = code.match(/"[^"\n]*"|'[^'\n]*'|`[^`]*`/g) ?? []
  const classes = strings.flatMap((value) => value.slice(1, -1).split(/\s+/))

  expect(classes.filter((name) => glued.test(name))).toEqual([])
})

test.each(components)('%s takes its style from the theme', (file) => {
  const code = readFileSync(join(SRC, file), 'utf8')

  for (const [what, pattern] of LITERALS) {
    expect(code.match(pattern)?.[0], what).toBeUndefined()
  }
})
