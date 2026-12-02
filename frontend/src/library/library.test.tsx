// @vitest-environment jsdom
// The library screen against an in-memory API.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { Fragment, StrictMode } from 'react'
import { createMemoryRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'

import { ApiError, type Api } from '@/lib/api'
import { ApiContext } from '@/lib/api-context'

import { LibraryScreen } from './LibraryScreen'
import type { DocumentItem, Topic } from './types'
import { UploadQueueProvider } from './UploadQueue'
import { useUploads } from './upload-context'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

const topic = (id: number, name: string, parent_id: number | null = null): Topic => ({
  id,
  name,
  parent_id,
  created_at: '2026-01-01T00:00:00Z',
})

const doc = (
  id: number,
  filename: string,
  topic_ids: number[] = [],
  status: DocumentItem['status'] = 'ready',
): DocumentItem => ({
  id,
  filename,
  status,
  error_message: null,
  page_count: 10,
  chunk_count: 5,
  question_count: 3,
  topic_ids,
  created_at: '2026-01-01T00:00:00Z',
})

type Call = { method: string; path: string; body?: unknown }

/** A tiny fake of the backend: enough rules to see the screen react. */
function setup(
  initial: { topics: Topic[]; documents: DocumentItem[] },
  url = '/biblioteca',
  strict = false,
) {
  const state = { topics: [...initial.topics], documents: [...initial.documents] }
  const calls: Call[] = []
  const uploads: { file: File; resolve: (d: DocumentItem) => void; reject: (e: unknown) => void }[] = []

  const api = (async (path: string, init: RequestInit = {}) => {
    const method = init.method ?? 'GET'
    const body = typeof init.body === 'string' ? JSON.parse(init.body) : init.body
    const call: Call = { method, path, body }

    calls.push(call)

    if (method === 'GET' && path === '/topics') return structuredClone(state.topics)
    if (method === 'GET' && path === '/documents') return structuredClone(state.documents)

    if (method === 'POST' && path === '/topics') {
      const clash = state.topics.some(
        (t) => t.parent_id === body.parent_id && t.name.toLowerCase() === body.name.toLowerCase(),
      )

      if (clash) throw new ApiError(409, 'A folder with that name already exists here')

      const created = topic(state.topics.length + 100, body.name, body.parent_id)

      state.topics.push(created)
      return created
    }

    if (method === 'DELETE' && /^\/topics\/\d+$/.test(path)) {
      const id = Number(path.split('/')[2])
      const gone = new Set([id])

      for (const t of state.topics) if (gone.has(t.parent_id ?? -1)) gone.add(t.id)
      state.topics = state.topics.filter((t) => !gone.has(t.id))
      state.documents = state.documents.map((d) => ({
        ...d,
        topic_ids: d.topic_ids.filter((t) => !gone.has(t)),
      }))
      return undefined
    }

    const link = path.match(/^\/topics\/(\d+)\/documents\/(\d+)$/)

    if (link && (method === 'PUT' || method === 'DELETE')) {
      const [folder, id] = [Number(link[1]), Number(link[2])]

      state.documents = state.documents.map((d) =>
        d.id !== id
          ? d
          : {
              ...d,
              topic_ids:
                method === 'PUT'
                  ? [...new Set([...d.topic_ids, folder])]
                  : d.topic_ids.filter((t) => t !== folder),
            },
      )
      return undefined
    }

    if (method === 'DELETE' && /^\/documents\/\d+$/.test(path)) {
      state.documents = state.documents.filter((d) => d.id !== Number(path.split('/')[2]))
      return undefined
    }

    if (method === 'PATCH' && /^\/documents\/\d+$/.test(path)) {
      state.documents = state.documents.map((d) =>
        d.id === Number(path.split('/')[2]) ? { ...d, filename: body.filename } : d,
      )
      return undefined
    }

    if (method === 'POST' && path === '/documents') {
      return new Promise<DocumentItem>((resolve, reject) => {
        uploads.push({ file: (body as FormData).get('file') as File, resolve, reject })
      })
    }

    throw new Error(`unexpected call ${method} ${path}`)
  }) as Api

  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(
    [{ path: '/biblioteca', element: <LibraryScreen /> }],
    { initialEntries: [url] },
  )
  const Wrap = strict ? StrictMode : Fragment
  const view = render(
    <Wrap>
      <QueryClientProvider client={queryClient}>
        <ApiContext.Provider value={api}>
          <UploadQueueProvider>
            <RouterProvider router={router} />
          </UploadQueueProvider>
        </ApiContext.Provider>
      </QueryClientProvider>
    </Wrap>,
  )

  return { state, calls, uploads, router, view }
}

const pdf = (name: string, size = 10) => {
  const file = new File(['x'], name, { type: 'application/pdf' })

  Object.defineProperty(file, 'size', { value: size })
  return file
}

const chooseFiles = (...files: File[]) =>
  fireEvent.change(screen.getByLabelText('Elegir PDF'), { target: { files } })

const temario = [topic(1, 'Temario'), topic(2, 'Tema 1', 1), topic(3, 'Vacía')]

beforeEach(() => {
  // The screen is read in Spanish, with normal (not fake) timers by default.
})

describe('Biblioteca: carpetas y documentos', () => {
  test('while loading it says so', () => {
    const { view } = setup({ topics: [], documents: [] })

    expect(view.container.textContent).toContain('Cargando…')
  })

  test('the top level lists all the documents and the first folders', async () => {
    setup({
      topics: temario,
      documents: [doc(1, 'ley.pdf', [2]), doc(2, 'suelto.pdf')],
    })

    expect(await screen.findByText('ley.pdf')).toBeTruthy()
    expect(screen.getByText('suelto.pdf')).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Temario' })).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Vacía' })).toBeTruthy()
    // Not the nested one at this level.
    expect(screen.queryByRole('link', { name: 'Tema 1' })).toBeNull()
  })

  test('the folder in the URL shows its own documents and the way back', async () => {
    setup(
      { topics: temario, documents: [doc(1, 'ley.pdf', [2]), doc(2, 'suelto.pdf')] },
      '/biblioteca?carpeta=2',
    )

    expect(await screen.findByText('ley.pdf')).toBeTruthy()
    expect(screen.queryByText('suelto.pdf')).toBeNull()

    const trail = screen.getByRole('navigation', { name: 'Ruta de carpetas' })

    expect(within(trail).getByRole('link', { name: 'Todos mis documentos' })).toBeTruthy()
    expect(within(trail).getByRole('link', { name: 'Temario' })).toBeTruthy()
    expect(within(trail).getByText('Tema 1').getAttribute('aria-current')).toBe('page')
  })

  test('opening a folder changes the URL and the back button returns', async () => {
    const { router } = setup({ topics: temario, documents: [doc(1, 'ley.pdf', [2])] })

    fireEvent.click(await screen.findByRole('link', { name: 'Temario' }))
    expect(router.state.location.search).toBe('?carpeta=1')
    expect(await screen.findByRole('link', { name: 'Tema 1' })).toBeTruthy()

    await act(async () => {
      await router.navigate(-1)
    })
    expect(router.state.location.search).toBe('')
    expect(await screen.findByRole('link', { name: 'Vacía' })).toBeTruthy()
  })

  test('an empty folder says so', async () => {
    setup({ topics: temario, documents: [] }, '/biblioteca?carpeta=3')

    expect(await screen.findByText(/no tiene documentos todavía/)).toBeTruthy()
  })

  test.each(['99', 'abc', '-1', '1e3'])('an unknown folder (%s) is a clear message', async (raw) => {
    setup({ topics: temario, documents: [] }, `/biblioteca?carpeta=${raw}`)

    expect(await screen.findByText(/Esa carpeta no existe/)).toBeTruthy()
    expect(screen.getByRole('link', { name: /todos mis documentos/i })).toBeTruthy()
  })

  test('a failure to load is a message with a retry', async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const api = vi
      .fn<Api>()
      .mockRejectedValue(new ApiError(0, 'No se puede conectar.')) as unknown as Api
    const router = createMemoryRouter([{ path: '/biblioteca', element: <LibraryScreen /> }], {
      initialEntries: ['/biblioteca'],
    })

    render(
      <QueryClientProvider client={queryClient}>
        <ApiContext.Provider value={api}>
          <UploadQueueProvider>
            <RouterProvider router={router} />
          </UploadQueueProvider>
        </ApiContext.Provider>
      </QueryClientProvider>,
    )

    expect((await screen.findByRole('alert')).textContent).toContain('No se puede conectar.')
    expect(screen.getByRole('button', { name: 'Reintentar' })).toBeTruthy()
  })

  test('«Crear test con estos» appears only when something is chosen', async () => {
    setup({ topics: temario, documents: [doc(1, 'ley.pdf')] })
    await screen.findByText('ley.pdf')

    expect(screen.queryByText(/crear test con estos/i)).toBeNull()

    fireEvent.click(screen.getByRole('checkbox', { name: 'Elegir ley.pdf para un test' }))
    expect(screen.getByRole('button', { name: 'Crear test con estos' })).toBeTruthy()
    expect(screen.getByText('1 documento elegido')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Quitar selección' }))
    expect(screen.queryByText(/crear test con estos/i)).toBeNull()
  })

  test('creating a folder with a name already used shows the refusal at the field', async () => {
    setup({ topics: temario, documents: [] })
    fireEvent.click(await screen.findByRole('button', { name: /Nueva carpeta/ }))

    fireEvent.change(screen.getByLabelText('Nombre de la carpeta'), { target: { value: 'temario' } })
    fireEvent.click(screen.getByRole('button', { name: 'Crear' }))

    const alert = await screen.findByRole('alert')

    expect(alert.textContent).toBe('Ya hay una carpeta con ese nombre aquí.')
    // It stays open so the name can be fixed.
    expect(screen.getByLabelText('Nombre de la carpeta')).toBeTruthy()
  })

  test('a new folder is created inside the open one and shows up', async () => {
    const { calls } = setup({ topics: temario, documents: [] }, '/biblioteca?carpeta=1')

    fireEvent.click(await screen.findByRole('button', { name: /Nueva carpeta/ }))
    fireEvent.change(screen.getByLabelText('Nombre de la carpeta'), { target: { value: '  Tema 2  ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Crear' }))

    expect(await screen.findByRole('link', { name: 'Tema 2' })).toBeTruthy()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ name: 'Tema 2', parent_id: 1 })
  })

  test('the dialogs say where the folder goes, not the label again', async () => {
    setup({ topics: temario, documents: [] }, '/biblioteca?carpeta=1')

    fireEvent.click(await screen.findByRole('button', { name: /Nueva carpeta/ }))
    expect((await screen.findByRole('dialog')).textContent).toContain('Se creará dentro de «Temario».')
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))

    fireEvent.click(screen.getByRole('button', { name: /Renombrar carpeta/ }))
    expect((await screen.findByRole('dialog')).textContent).toContain('no puede repetirse')
  })

  test('at the depth limit the button to create folders is gone', async () => {
    const chain = [1, 2, 3, 4, 5].map((id) => topic(id, `N${id}`, id === 1 ? null : id - 1))

    setup({ topics: chain, documents: [] }, '/biblioteca?carpeta=5')

    expect(await screen.findByText(/como máximo 5 niveles/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Nueva carpeta/ })).toBeNull()
  })

  test('deleting a folder asks first, says the documents stay, and goes up', async () => {
    const { calls, router } = setup(
      { topics: temario, documents: [doc(1, 'ley.pdf', [2])] },
      '/biblioteca?carpeta=1',
    )

    fireEvent.click(await screen.findByRole('button', { name: /Eliminar carpeta/ }))

    const dialog = await screen.findByRole('dialog')

    expect(dialog.textContent).toContain('y sus 1 subcarpetas')
    expect(dialog.textContent).toContain('Los documentos no se borran')
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)

    fireEvent.click(within(dialog).getByRole('button', { name: 'Eliminar carpeta' }))

    expect(await screen.findByRole('link', { name: 'Vacía' })).toBeTruthy()
    expect(router.state.location.search).toBe('')
    // The document is still in the library.
    expect(screen.getByText('ley.pdf')).toBeTruthy()
  })

  test('cancelling the folder deletion changes nothing', async () => {
    const { calls } = setup({ topics: temario, documents: [] }, '/biblioteca?carpeta=1')

    fireEvent.click(await screen.findByRole('button', { name: /Eliminar carpeta/ }))
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancelar' }))

    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
  })
})

describe('Biblioteca: acciones sobre un documento', () => {
  test('«Quitar de esta carpeta» only unlinks and does not ask or delete', async () => {
    const { calls, state } = setup(
      { topics: temario, documents: [doc(1, 'ley.pdf', [1, 2])] },
      '/biblioteca?carpeta=2',
    )

    fireEvent.click(await screen.findByRole('button', { name: 'Quitar ley.pdf de esta carpeta' }))

    expect(await screen.findByText(/no tiene documentos todavía/)).toBeTruthy()
    expect(calls.find((c) => c.method === 'DELETE')?.path).toBe('/topics/2/documents/1')
    // Still in the other folder and in the library.
    expect(state.documents[0].topic_ids).toEqual([1])
  })

  test('after removing, «Deshacer» puts the document back in that folder', async () => {
    const { state } = setup(
      { topics: temario, documents: [doc(1, 'ley.pdf', [2])] },
      '/biblioteca?carpeta=2',
    )

    fireEvent.click(await screen.findByRole('button', { name: 'Quitar ley.pdf de esta carpeta' }))

    const notice = await screen.findByText(/ya no está en esa carpeta/)

    expect(notice.textContent).toContain('ley.pdf')
    // No confirmation dialog was needed.
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(state.documents[0].topic_ids).toEqual([])

    fireEvent.click(screen.getByRole('button', { name: 'Deshacer' }))

    expect(await screen.findByRole('button', { name: 'Quitar ley.pdf de esta carpeta' })).toBeTruthy()
    expect(state.documents[0].topic_ids).toEqual([2])
    expect(screen.queryByText(/ya no está en esa carpeta/)).toBeNull()
  })

  test('the offer to undo goes away by itself after a few seconds', async () => {
    vi.useFakeTimers()

    const { state } = setup(
      { topics: temario, documents: [doc(1, 'ley.pdf', [2])] },
      '/biblioteca?carpeta=2',
    )
    const tick = (ms: number) =>
      act(async () => {
        await vi.advanceTimersByTimeAsync(ms)
      })

    await tick(0)
    fireEvent.click(screen.getByRole('button', { name: 'Quitar ley.pdf de esta carpeta' }))
    await tick(0)
    expect(screen.queryByText(/ya no está en esa carpeta/)).not.toBeNull()

    await tick(7000)
    expect(screen.queryByText(/ya no está en esa carpeta/)).not.toBeNull()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500)
    })
    expect(screen.queryByText(/ya no está en esa carpeta/)).toBeNull()
    // Not undone: it stays removed.
    expect(state.documents[0].topic_ids).toEqual([])
  })

  test('every button and link has a name a screen reader can read', async () => {
    setup(
      { topics: temario, documents: [doc(1, 'ley.pdf', [2])] },
      '/biblioteca?carpeta=2',
    )
    await screen.findByText('ley.pdf')

    for (const element of [...screen.getAllByRole('button'), ...screen.getAllByRole('link')]) {
      const name = element.getAttribute('aria-label') ?? element.textContent ?? ''

      expect(name.trim(), element.outerHTML).not.toBe('')
    }
    // Icons that only decorate are hidden from the reader.
    for (const icon of document.querySelectorAll('svg')) {
      expect(icon.getAttribute('aria-hidden'), icon.outerHTML).toBe('true')
    }
  })

  test('«Quitar de esta carpeta» is not offered at the top level', async () => {
    setup({ topics: temario, documents: [doc(1, 'ley.pdf')] })
    await screen.findByText('ley.pdf')

    expect(screen.queryByRole('button', { name: /de esta carpeta/ })).toBeNull()
    expect(screen.getByRole('button', { name: 'Eliminar ley.pdf' })).toBeTruthy()
  })

  test('«Eliminar» warns about everything it removes and keeps the history', async () => {
    const { state } = setup({ topics: temario, documents: [doc(1, 'ley.pdf', [2])] })

    fireEvent.click(await screen.findByRole('button', { name: 'Eliminar ley.pdf' }))

    const dialog = await screen.findByRole('dialog')

    expect(dialog.textContent).toContain('de todas las carpetas')
    expect(dialog.textContent).toContain('se conservan en tu historial')
    expect(state.documents).toHaveLength(1)

    fireEvent.click(within(dialog).getByRole('button', { name: 'Eliminar documento' }))

    expect(await screen.findByText(/Aún no has subido ningún documento/)).toBeTruthy()
    expect(state.documents).toHaveLength(0)
  })

  test('renaming a document sends the new name', async () => {
    const { calls } = setup({ topics: temario, documents: [doc(1, 'scan-0042.pdf')] })

    fireEvent.click(await screen.findByRole('button', { name: 'Renombrar scan-0042.pdf' }))

    const field = await screen.findByLabelText('Nombre del documento')

    expect((field as HTMLInputElement).value).toBe('scan-0042.pdf')
    // Saving the same name is not offered.
    expect((screen.getByRole('button', { name: 'Guardar' }) as HTMLButtonElement).disabled).toBe(true)

    fireEvent.change(field, { target: { value: 'Ley 4/2015' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))

    expect(await screen.findByText('Ley 4/2015')).toBeTruthy()
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ filename: 'Ley 4/2015' })
  })

  test('a document can be added to another folder, not to those it is already in', async () => {
    const { state } = setup({ topics: temario, documents: [doc(1, 'ley.pdf', [1])] })

    fireEvent.click(await screen.findByRole('button', { name: 'Añadir ley.pdf a otra carpeta' }))

    const select = (await screen.findByLabelText('Carpeta')) as HTMLSelectElement
    const labels = Array.from(select.options).map((o) => o.textContent)

    expect(labels).toEqual(['Elige una carpeta', 'Temario / Tema 1', 'Vacía'])

    fireEvent.change(select, { target: { value: '3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Añadir' }))

    await vi.waitFor(() => expect(state.documents[0].topic_ids).toEqual([1, 3]))
  })

  test('a processing document is marked, and a failed one says so', async () => {
    setup({
      topics: [],
      documents: [
        doc(1, 'a.pdf', [], 'processing'),
        { ...doc(2, 'b.pdf', [], 'failed'), error_message: 'El PDF no tiene texto.' },
      ],
    })

    expect(await screen.findByText('Procesando…')).toBeTruthy()
    expect(screen.getByText(/No se ha podido procesar\. El PDF no tiene texto\./)).toBeTruthy()
  })
})

describe('Biblioteca: elegir contenido para un test', () => {
  test('only processed documents can be chosen', async () => {
    setup({
      topics: [],
      documents: [
        doc(1, 'listo.pdf'),
        doc(2, 'procesando.pdf', [], 'processing'),
        doc(3, 'fallido.pdf', [], 'failed'),
      ],
    })
    await screen.findByText('listo.pdf')

    const box = (name: string) =>
      screen.getByRole('checkbox', { name: `Elegir ${name} para un test` }) as HTMLInputElement

    expect(box('listo.pdf').disabled).toBe(false)
    expect(box('procesando.pdf').disabled).toBe(true)
    expect(box('fallido.pdf').disabled).toBe(true)
  })

  test('the chosen documents go in the URL, with the folder as origin', async () => {
    const { router } = setup(
      { topics: temario, documents: [doc(1, 'a.pdf', [2]), doc(2, 'b.pdf', [2])] },
      '/biblioteca?carpeta=2',
    )
    await screen.findByText('a.pdf')

    fireEvent.click(screen.getByRole('checkbox', { name: 'Elegir a.pdf para un test' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'Elegir b.pdf para un test' }))
    expect(screen.getByText('2 documentos elegidos')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Crear test con estos' }))

    await vi.waitFor(() =>
      expect(router.state.location.pathname + router.state.location.search).toBe(
        '/tests/nuevo?documentos=1%2C2&origen=2',
      ),
    )
  })

  test('at the top level there is no origin folder', async () => {
    const { router } = setup({ topics: temario, documents: [doc(7, 'a.pdf')] })
    await screen.findByText('a.pdf')

    fireEvent.click(screen.getByRole('checkbox', { name: 'Elegir a.pdf para un test' }))
    fireEvent.click(screen.getByRole('button', { name: 'Crear test con estos' }))

    await vi.waitFor(() => expect(router.state.location.search).toBe('?documentos=7'))
  })

  test('a folder can be used as a whole, with its subfolders', async () => {
    const { router } = setup({ topics: temario, documents: [] }, '/biblioteca?carpeta=1')

    fireEvent.click(await screen.findByRole('button', { name: /Crear test de esta carpeta/ }))

    await vi.waitFor(() => expect(router.state.location.search).toBe('?carpetas=1&origen=1'))
  })

  test('there is no «de esta carpeta» button at the top level', async () => {
    setup({ topics: temario, documents: [] })
    await screen.findByRole('link', { name: 'Temario' })

    expect(screen.queryByRole('button', { name: /de esta carpeta/ })).toBeNull()
  })

  test('the choice does not follow you into another folder', async () => {
    setup({ topics: temario, documents: [doc(1, 'a.pdf', [1, 2])] })
    await screen.findByText('a.pdf')

    fireEvent.click(screen.getByRole('checkbox', { name: 'Elegir a.pdf para un test' }))
    expect(screen.getByText('1 documento elegido')).toBeTruthy()

    fireEvent.click(screen.getByRole('link', { name: 'Temario' }))
    await screen.findByRole('link', { name: 'Tema 1' })

    // Nothing chosen out of sight in the new folder.
    expect(screen.queryByText(/documento elegido/)).toBeNull()
    expect(
      (screen.getByRole('checkbox', { name: 'Elegir a.pdf para un test' }) as HTMLInputElement).checked,
    ).toBe(false)
  })

  test('each checkbox has a touch area of 44 px', async () => {
    setup({ topics: [], documents: [doc(1, 'a.pdf')] })
    await screen.findByText('a.pdf')

    const label = screen.getByRole('checkbox', { name: /Elegir a.pdf/ }).closest('label')!

    expect(label.className).toContain('size-11')
  })
})

describe('Biblioteca: sondeo de documentos en proceso', () => {
  const documentReads = (calls: Call[]) =>
    calls.filter((c) => c.method === 'GET' && c.path === '/documents').length

  async function tick(ms: number) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms)
    })
  }

  test('reads again every 3 s while something processes, and stops when it is ready', async () => {
    vi.useFakeTimers()

    const { calls, state } = setup({ topics: [], documents: [doc(1, 'a.pdf', [], 'processing')] })

    await tick(0)
    expect(documentReads(calls)).toBe(1)

    await tick(3000)
    expect(documentReads(calls)).toBe(2)

    state.documents = [doc(1, 'a.pdf')]
    await tick(3000)
    expect(documentReads(calls)).toBe(3)

    // Ready: no more reads.
    await tick(30000)
    expect(documentReads(calls)).toBe(3)
  })

  test('does not poll when nothing is processing', async () => {
    vi.useFakeTimers()

    const { calls } = setup({ topics: [], documents: [doc(1, 'a.pdf')] })

    await tick(0)
    await tick(30000)
    expect(documentReads(calls)).toBe(1)
  })

  test('leaving the screen stops the polling', async () => {
    vi.useFakeTimers()

    const { calls, view } = setup({ topics: [], documents: [doc(1, 'a.pdf', [], 'processing')] })

    await tick(0)
    await tick(3000)
    expect(documentReads(calls)).toBe(2)

    view.unmount()
    await tick(30000)
    expect(documentReads(calls)).toBe(2)
  })
})

describe('Biblioteca: subida de varios PDF', () => {
  test('they go one after another, each with its own state', async () => {
    const { uploads, calls } = setup({ topics: temario, documents: [] }, '/biblioteca?carpeta=2')

    await screen.findByRole('button', { name: /Subir PDF/ })
    chooseFiles(pdf('a.pdf'), pdf('b.pdf'), pdf('c.pdf'))

    // Only the first one is on its way.
    await vi.waitFor(() => expect(uploads).toHaveLength(1))
    expect(uploads[0].file.name).toBe('a.pdf')
    expect(screen.getByText('Subiendo…')).toBeTruthy()
    expect(screen.getAllByText('En cola')).toHaveLength(2)

    await act(async () => uploads[0].resolve(doc(10, 'a.pdf')))
    await vi.waitFor(() => expect(uploads).toHaveLength(2))
    expect(uploads[1].file.name).toBe('b.pdf')

    // The second one fails: the third still goes.
    await act(async () => uploads[1].reject(new ApiError(409, 'You already uploaded this document')))
    await vi.waitFor(() => expect(uploads).toHaveLength(3))

    expect(await screen.findByText(/Ya habías subido este documento\./)).toBeTruthy()
    expect(screen.getByText('Subido')).toBeTruthy()

    // The first one was linked to the open folder.
    expect(calls.some((c) => c.method === 'PUT' && c.path === '/topics/2/documents/10')).toBe(true)
  })

  test('a file that is not a PDF or too big is never sent', async () => {
    const { uploads, calls } = setup({ topics: [], documents: [] })

    await screen.findByRole('button', { name: /Subir PDF/ })
    chooseFiles(
      new File(['x'], 'notas.txt', { type: 'text/plain' }),
      pdf('enorme.pdf', 51 * 1024 * 1024),
    )

    expect(await screen.findByText(/No es un PDF\./)).toBeTruthy()
    expect(screen.getByText(/Supera los 50 MB\./)).toBeTruthy()
    expect(uploads).toHaveLength(0)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    // Retrying the same file would fail the same way.
    expect(screen.queryByRole('button', { name: 'Reintentar' })).toBeNull()
  })

  test('a failed upload can be retried and a finished one dismissed', async () => {
    const { uploads } = setup({ topics: [], documents: [] })

    await screen.findByRole('button', { name: /Subir PDF/ })
    chooseFiles(pdf('a.pdf'))
    await vi.waitFor(() => expect(uploads).toHaveLength(1))
    await act(async () => uploads[0].reject(new ApiError(0, 'No se puede conectar.')))

    expect((await screen.findByRole('alert')).textContent).toContain('No se puede conectar.')

    fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }))
    await vi.waitFor(() => expect(uploads).toHaveLength(2))
    await act(async () => uploads[1].resolve(doc(1, 'a.pdf')))

    fireEvent.click(await screen.findByRole('button', { name: 'Quitar a.pdf de la lista' }))
    expect(screen.queryByText('Subido')).toBeNull()
  })

  test('under StrictMode (effects run twice) each file is still sent once, and a retry once', async () => {
    const { uploads } = setup({ topics: [], documents: [] }, '/biblioteca', true)

    await screen.findByRole('button', { name: /Subir PDF/ })
    chooseFiles(pdf('a.pdf'), pdf('b.pdf'))
    await vi.waitFor(() => expect(uploads).toHaveLength(1))
    await act(async () => uploads[0].reject(new ApiError(502, 'The file could not be stored. Try again.')))
    await vi.waitFor(() => expect(uploads).toHaveLength(2))
    await act(async () => uploads[1].resolve(doc(2, 'b.pdf')))

    fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }))
    await vi.waitFor(() => expect(uploads).toHaveLength(3))
    // Give a duplicate send the chance to show up.
    await act(async () => new Promise((done) => setTimeout(done, 50)))
    expect(uploads.map((u) => u.file.name)).toEqual(['a.pdf', 'b.pdf', 'a.pdf'])
  })

  test('signing out (the layout unmounts) aborts the upload and sends nothing more', async () => {
    const signals: AbortSignal[] = []
    const calls: string[] = []
    const api = ((path: string, init: RequestInit = {}) => {
      calls.push(`${init.method ?? 'GET'} ${path}`)
      if (path === '/documents' && init.method === 'POST') {
        signals.push(init.signal!)
        return new Promise((_, reject) =>
          init.signal!.addEventListener('abort', () => reject(new ApiError(0, 'cancelado'))),
        )
      }
      return Promise.resolve([])
    }) as Api
    const queryClient = new QueryClient()
    let queue!: ReturnType<typeof useUploads>

    function Spy() {
      queue = useUploads()
      return null
    }

    const view = render(
      <QueryClientProvider client={queryClient}>
        <ApiContext.Provider value={api}>
          <UploadQueueProvider>
            <Spy />
          </UploadQueueProvider>
        </ApiContext.Provider>
      </QueryClientProvider>,
    )

    act(() => queue.add([pdf('a.pdf'), pdf('b.pdf')], 2))
    await vi.waitFor(() => expect(signals).toHaveLength(1))
    expect(signals[0].aborted).toBe(false)

    view.unmount()

    expect(signals[0].aborted).toBe(true)
    await new Promise((done) => setTimeout(done, 50))
    // The second file never started, and nothing was linked to a folder.
    expect(calls.filter((c) => c === 'POST /documents')).toHaveLength(1)
    expect(calls.some((c) => c.startsWith('PUT'))).toBe(false)
  })

  test('a new session starts with an empty queue', async () => {
    const api = (() => new Promise(() => {})) as Api
    const queryClient = new QueryClient()
    let queue!: ReturnType<typeof useUploads>

    function Spy() {
      queue = useUploads()
      return null
    }

    const mount = () =>
      render(
        <QueryClientProvider client={queryClient}>
          <ApiContext.Provider value={api}>
            <UploadQueueProvider>
              <Spy />
            </UploadQueueProvider>
          </ApiContext.Provider>
        </QueryClientProvider>,
      )
    const first = mount()

    act(() => queue.add([pdf('a.pdf')], null))
    expect(queue.items).toHaveLength(1)
    first.unmount()
    mount()
    expect(queue.items).toHaveLength(0)
  })

  test('closing the tab while uploading asks for confirmation', async () => {
    const { uploads } = setup({ topics: [], documents: [] })

    await screen.findByRole('button', { name: /Subir PDF/ })
    chooseFiles(pdf('a.pdf'))
    await vi.waitFor(() => expect(uploads).toHaveLength(1))

    const during = new Event('beforeunload', { cancelable: true })

    window.dispatchEvent(during)
    expect(during.defaultPrevented).toBe(true)

    await act(async () => uploads[0].resolve(doc(1, 'a.pdf')))
    await screen.findByText('Subido')

    const after = new Event('beforeunload', { cancelable: true })

    window.dispatchEvent(after)
    expect(after.defaultPrevented).toBe(false)
  })
})
