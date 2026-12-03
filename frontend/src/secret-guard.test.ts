// @vitest-environment node
// The build must refuse a secret key in any VITE_* variable, and its output
// must show neither the key nor anything inside it. All keys here are fake.

import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { resolveConfig } from 'vite'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'

import { secretVariables } from './lib/secret-guard.ts'

const root = fileURLToPath(new URL('..', import.meta.url))
const part = (text: string) => Buffer.from(text).toString('base64url')
const jwt = (claims: object) =>
  [part('{"alg":"HS256"}'), part(JSON.stringify(claims)), 'zzleak-signature'].join('.')

const SECRET = 'sb_secret_zzleak0123456789'
const SERVICE_ROLE = jwt({ role: 'service_role', ref: 'zzleak-ref' })
// A payload whose base64url form differs from plain base64.
const URL_SAFE = jwt({ ref: '??????>>>>>>', role: 'service_role' })

let temp: string

beforeEach(() => {
  temp = mkdtempSync(join(tmpdir(), 'opoml-guard-'))
})

afterEach(() => {
  vi.unstubAllEnvs()
  rmSync(temp, { recursive: true, force: true })
})

describe('which variables hold a secret key', () => {
  test('the fake URL-safe key really uses the URL alphabet', () => {
    expect(URL_SAFE.split('.')[1]).toMatch(/[-_]/)
  })

  test.each([
    ['an sb_secret_ key', SECRET],
    ['a service_role token', SERVICE_ROLE],
    ['a base64url payload', URL_SAFE],
    ['spaces around it', `  ${SECRET}\n`],
  ])('finds %s', (_, value) => {
    expect(secretVariables({ VITE_SUPABASE_ANON_KEY: value })).toEqual([
      'VITE_SUPABASE_ANON_KEY',
    ])
  })

  test('looks at every VITE_ variable and names all the bad ones', () => {
    expect(
      secretVariables({
        VITE_SUPABASE_ANON_KEY: 'sb_publishable_abc',
        VITE_UNUSED: SECRET,
        VITE_API_URL: SERVICE_ROLE,
      }),
    ).toEqual(['VITE_UNUSED', 'VITE_API_URL'])
  })

  test.each([
    ['a publishable key', 'sb_publishable_abc'],
    ['an anon token', jwt({ role: 'anon' })],
    ['an empty value', ''],
    ['an address', 'http://127.0.0.1:8000'],
  ])('accepts %s', (_, value) => {
    expect(secretVariables({ VITE_SUPABASE_ANON_KEY: value })).toEqual([])
  })

  test('ignores what Vite does not publish', () => {
    expect(
      secretVariables({ SUPABASE_SERVICE_ROLE_KEY: SECRET, DEV: false }),
    ).toEqual([])
  })
})

describe('the Vite configuration', () => {
  // envDir: false, so a developer's .env.local plays no part. The result is
  // reduced to a word: a failure must not print the configuration.
  const resolve = (command: 'build' | 'serve', envDir: string | false = false) =>
    resolveConfig({ root, envDir, logLevel: 'silent' }, command).then(
      () => 'resolved',
    )

  test('refuses to build with a secret key in the environment', async () => {
    vi.stubEnv('VITE_SUPABASE_ANON_KEY', SECRET)

    await expect(resolve('build')).rejects.toThrow(
      'VITE_SUPABASE_ANON_KEY: secret key',
    )
  })

  test('refuses to build with a secret key in an env file', async () => {
    writeFileSync(join(temp, '.env.local'), `VITE_FROM_FILE=${SERVICE_ROLE}\n`)

    await expect(resolve('build', temp)).rejects.toThrow(
      'VITE_FROM_FILE: secret key',
    )
  })

  test('builds with a public key', async () => {
    vi.stubEnv('VITE_SUPABASE_ANON_KEY', 'sb_publishable_abc')

    await expect(resolve('build')).resolves.toBe('resolved')
  })

  test('leaves the development server alone', async () => {
    vi.stubEnv('VITE_SUPABASE_ANON_KEY', SECRET)

    await expect(resolve('serve')).resolves.toBe('resolved')
  })
})

describe('the output of a blocked build', () => {
  test.each([
    ['an sb_secret_ key', SECRET],
    ['a service_role token', SERVICE_ROLE],
  ])('shows neither %s nor its content', (_, key) => {
    // The same command as "npm run build" after the type check. The output
    // directory is temporary in case the guard fails and the build goes on.
    const run = spawnSync(
      process.execPath,
      [join(root, 'node_modules/vite/bin/vite.js'), 'build', '--outDir', temp],
      {
        cwd: root,
        env: { ...process.env, NODE_ENV: 'production', VITE_SUPABASE_ANON_KEY: key },
        encoding: 'utf8',
        timeout: 60_000,
      },
    )
    const output = `${run.stdout}${run.stderr}`
    // The key, each of its pieces and what they decode to.
    const forbidden = [
      key,
      ...key.split('.'),
      'zzleak',
      'service_role',
    ]

    expect(run.status).not.toBe(0)
    expect(output).toContain('VITE_SUPABASE_ANON_KEY: secret key')
    expect(forbidden.filter((text) => output.includes(text))).toEqual([])
  }, 90_000)
})
