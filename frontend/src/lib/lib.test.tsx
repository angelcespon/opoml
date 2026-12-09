// @vitest-environment jsdom
// What happens when VITE_API_URL is wrong or the API is not there.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, test, vi } from 'vitest'

import { ApiStatus } from '@/components/ApiStatus'

import {
  createApi,
  NOT_THE_API,
  TOO_SLOW,
  UNREACHABLE,
} from './api'
import { readConfig } from './config'
import { checkApi } from './health'

afterEach(cleanup)

const WEB = 'http://localhost:5173'
const ENV = {
  VITE_SUPABASE_URL: 'https://p.supabase.co',
  VITE_SUPABASE_ANON_KEY: 'sb_publishable_x',
}

function answer(body: unknown, status = 200) {
  return vi.fn<typeof fetch>(
    async () => new Response(body as BodyInit, { status }),
  )
}

describe('VITE_API_URL', () => {
  test.each([
    'http://localhost:5173',
    'http://localhost:5173/',
    'http://localhost:5173/api',
  ])('%s is this very web', (apiUrl) => {
    const result = readConfig({ ...ENV, VITE_API_URL: apiUrl }, WEB)

    expect(result).toEqual({
      problems: [expect.stringContaining('apunta a esta misma web')],
    })
  })

  test.each(['http://127.0.0.1:8000', 'http://localhost:8000', 'https://api.example.com'])(
    '%s is another origin',
    (apiUrl) => {
      expect(readConfig({ ...ENV, VITE_API_URL: apiUrl }, WEB)).toHaveProperty(
        'config',
      )
    },
  )

  test.each(['localhost:8000', '8000', 'api'])('%s is not an address', (apiUrl) => {
    const result = readConfig({ ...ENV, VITE_API_URL: apiUrl }, WEB)

    expect(result).toEqual({
      problems: [expect.stringContaining('no es una dirección válida')],
    })
  })
})

describe('the API client when the answer is wrong', () => {
  const make = (fetcher: typeof fetch, timeoutMs?: number) =>
    createApi({
      baseUrl: 'http://api',
      getToken: async () => 'abc',
      onUnauthorized: () => {},
      fetcher,
      timeoutMs,
    })

  test('a page of HTML instead of JSON is an error, not data', async () => {
    const api = make(answer('<!doctype html><html></html>'))

    await expect(api('/me')).rejects.toMatchObject({
      status: 200,
      message: NOT_THE_API,
    })
  })

  test('a silent server ends in an error', async () => {
    const api = make(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init!.signal!.addEventListener('abort', () => reject(init!.signal!.reason))
        }),
      20,
    )

    await expect(api('/me')).rejects.toMatchObject({ status: 0, message: TOO_SLOW })
  })

  test('an unreachable server says what to check', async () => {
    const api = make(async () => {
      throw new TypeError('Failed to fetch')
    })

    await expect(api('/me')).rejects.toMatchObject({
      status: 0,
      message: UNREACHABLE,
    })
    expect(UNREACHABLE).toContain('FRONTEND_ORIGINS')
  })
})

describe('checking the API at start', () => {
  test('the API answers', async () => {
    const fetcher = answer(JSON.stringify({ status: 'ok', service: 'OpoML' }))

    await expect(checkApi('http://api', fetcher)).resolves.toBeNull()
    expect(fetcher.mock.calls[0][0]).toBe('http://api/')
  })

  test.each([
    ['nothing there', () => Promise.reject(new TypeError('Failed to fetch')), UNREACHABLE],
    ['the web itself', () => Promise.resolve(new Response('<html></html>')), NOT_THE_API],
    ['another server', () => Promise.resolve(new Response('{"service":"x"}')), NOT_THE_API],
    ['an error', () => Promise.resolve(new Response('{}', { status: 502 })), NOT_THE_API],
  ])('%s', async (_name, respond, expected) => {
    const problem = await checkApi('http://api', respond as typeof fetch)

    expect(problem).toBe(`${expected} (http://api)`)
  })
})

describe('the warning on screen', () => {
  function show(check: () => Promise<string | null>) {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ApiStatus check={check} />
      </QueryClientProvider>,
    )
  }

  test('says nothing when the API is fine', async () => {
    const check = vi.fn(async () => null)
    show(check)

    await vi.waitFor(() => expect(check).toHaveBeenCalled())
    expect(screen.queryByRole('alert')).toBeNull()
  })

  test('warns, and checks again on request', async () => {
    const check = vi
      .fn<() => Promise<string | null>>()
      .mockResolvedValueOnce('No hay API.')
      .mockResolvedValueOnce(null)
    show(check)

    expect((await screen.findByRole('alert')).textContent).toContain('No hay API.')
    fireEvent.click(screen.getByRole('button', { name: 'Volver a comprobar' }))

    await vi.waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
    expect(check).toHaveBeenCalledTimes(2)
  })
})
