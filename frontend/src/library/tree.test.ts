import { describe, expect, test } from 'vitest'

import {
  canCreateInside,
  childrenOf,
  depthOf,
  descendantCount,
  documentsIn,
  folderOptions,
  MAX_DEPTH,
  pathTo,
} from './tree'
import type { DocumentItem, Topic } from './types'

const topic = (id: number, name: string, parent_id: number | null = null): Topic => ({
  id,
  name,
  parent_id,
  created_at: '2026-01-01T00:00:00Z',
})

const doc = (id: number, filename: string, topic_ids: number[] = []): DocumentItem => ({
  id,
  filename,
  status: 'ready',
  error_message: null,
  page_count: 10,
  chunk_count: 5,
  question_count: 0,
  topic_ids,
  created_at: '2026-01-01T00:00:00Z',
})

// Temario ── Tema 2
//         └─ Tema 10 ── Anexos     (Vacía is empty, at the top level)
const topics = [
  topic(1, 'Temario'),
  topic(2, 'Tema 2', 1),
  topic(3, 'Tema 10', 1),
  topic(4, 'Anexos', 3),
  topic(5, 'Vacía'),
]

describe('the folder tree', () => {
  test('the children of a folder are sorted as a person would (2 before 10)', () => {
    expect(childrenOf(topics, 1).map((t) => t.name)).toEqual(['Tema 2', 'Tema 10'])
    expect(childrenOf(topics, null).map((t) => t.name)).toEqual(['Temario', 'Vacía'])
  })

  test('an empty folder has no children and is still listed', () => {
    expect(childrenOf(topics, 5)).toEqual([])
    expect(childrenOf(topics, null).some((t) => t.id === 5)).toBe(true)
  })

  test('the path goes from the top level down', () => {
    expect(pathTo(topics, 4)?.map((t) => t.name)).toEqual(['Temario', 'Tema 10', 'Anexos'])
  })

  test('an unknown folder, or one whose parent is missing, has no path', () => {
    expect(pathTo(topics, 99)).toBeNull()
    expect(pathTo([topic(7, 'Huérfana', 99)], 7)).toBeNull()
  })

  test('a loop does not hang', () => {
    expect(pathTo([topic(1, 'A', 2), topic(2, 'B', 1)], 1)).toBeNull()
  })

  test('depth: the top level is 0 and the limit blocks a sixth level', () => {
    const chain = [1, 2, 3, 4, 5].map((id) => topic(id, `N${id}`, id === 1 ? null : id - 1))

    expect(depthOf(chain, null)).toBe(0)
    expect(depthOf(chain, 5)).toBe(MAX_DEPTH)
    expect(canCreateInside(chain, 4)).toBe(true)
    expect(canCreateInside(chain, 5)).toBe(false)
  })

  test('counts the subfolders at any depth', () => {
    expect(descendantCount(topics, 1)).toBe(3)
    expect(descendantCount(topics, 5)).toBe(0)
  })

  test('the top level lists every document, a folder only its own', () => {
    const documents = [doc(1, 'b.pdf', [2]), doc(2, 'a.pdf'), doc(3, 'c.pdf', [2, 3])]

    expect(documentsIn(documents, null).map((d) => d.id)).toEqual([2, 1, 3])
    expect(documentsIn(documents, 2).map((d) => d.id)).toEqual([1, 3])
    expect(documentsIn(documents, 5)).toEqual([])
  })

  test('a document in two folders appears in both', () => {
    const documents = [doc(1, 'a.pdf', [2, 3])]

    expect(documentsIn(documents, 2)).toHaveLength(1)
    expect(documentsIn(documents, 3)).toHaveLength(1)
  })

  test('the picker lists every folder with its full path', () => {
    expect(folderOptions(topics).map((o) => o.label)).toEqual([
      'Temario',
      'Temario / Tema 2',
      'Temario / Tema 10',
      'Temario / Tema 10 / Anexos',
      'Vacía',
    ])
  })
})
