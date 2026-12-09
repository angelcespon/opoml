// The folders arrive as a flat list with parent_id; the tree is built here.

import type { DocumentItem, Topic } from './types'

/** Folders can be at most this deep; the API enforces it, this only hints. */
export const MAX_DEPTH = 5

const collator = new Intl.Collator('es', { numeric: true, sensitivity: 'base' })

/** The folders directly inside `parentId` (null: the top level), by name. */
export function childrenOf(topics: Topic[], parentId: number | null): Topic[] {
  return topics
    .filter((topic) => topic.parent_id === parentId)
    .sort((a, b) => collator.compare(a.name, b.name))
}

/** From a top-level folder down to `id`, or null if there is no such folder. */
export function pathTo(topics: Topic[], id: number): Topic[] | null {
  const byId = new Map(topics.map((topic) => [topic.id, topic]))
  const path: Topic[] = []
  let current = byId.get(id)

  while (current) {
    path.unshift(current)

    if (current.parent_id === null) return path
    if (path.length > topics.length) return null // a loop: never expected

    current = byId.get(current.parent_id)
  }

  return null // an unknown folder, or one whose parent is missing
}

/** 0 for the top level, 1 for a top-level folder, and so on. */
export function depthOf(topics: Topic[], id: number | null): number {
  return id === null ? 0 : (pathTo(topics, id)?.length ?? 0)
}

export function canCreateInside(topics: Topic[], id: number | null): boolean {
  return depthOf(topics, id) < MAX_DEPTH
}

/** All the folders below `id`, at any depth. */
export function descendantCount(topics: Topic[], id: number): number {
  const direct = childrenOf(topics, id)

  return direct.reduce(
    (total, child) => total + descendantCount(topics, child.id),
    direct.length,
  )
}

/** The top level lists every document; a folder lists its own. */
export function documentsIn(
  documents: DocumentItem[],
  folderId: number | null,
): DocumentItem[] {
  const shown =
    folderId === null
      ? documents
      : documents.filter((item) => item.topic_ids.includes(folderId))

  return [...shown].sort((a, b) => collator.compare(a.filename, b.filename))
}

/** "Tema 1 / Normativa" for every folder, in path order, for a picker. */
export function folderOptions(topics: Topic[]): { id: number; label: string }[] {
  const options: { id: number; label: string }[] = []

  const walk = (parentId: number | null, prefix: string) => {
    for (const topic of childrenOf(topics, parentId)) {
      const label = prefix ? `${prefix} / ${topic.name}` : topic.name

      options.push({ id: topic.id, label })
      walk(topic.id, label)
    }
  }

  walk(null, '')

  return options
}
