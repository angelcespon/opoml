// The API answers in English; the user reads Spanish. One place for the texts.

import { ApiError } from '@/lib/api'

export const MAX_UPLOAD_MB = 50

const BY_DETAIL: [RegExp, string][] = [
  [/folder with that name already exists/i, 'Ya hay una carpeta con ese nombre aquí.'],
  [/at most \d+ levels/i, 'Las carpetas pueden tener como máximo 5 niveles.'],
  [/cannot be moved inside itself/i, 'Una carpeta no puede ir dentro de sí misma.'],
  [/already uploaded this document/i, 'Ya habías subido este documento.'],
  [/file is too large/i, `El fichero supera los ${MAX_UPLOAD_MB} MB.`],
  [/not a PDF/i, 'El fichero no es un PDF.'],
  [/could not be stored/i, 'No se ha podido guardar el fichero. Inténtalo de nuevo.'],
  [/file is unavailable/i, 'El fichero no está disponible ahora mismo.'],
  [/(folder|document).* not found/i, 'Ya no existe. Quizá se borró desde otro sitio: recarga la lista.'],
]

export function describeError(error: unknown): string {
  if (!(error instanceof ApiError)) return 'No se ha podido completar la acción.'

  // Status 0 (no answer) and 200 (an answer that is not the API's) carry
  // messages we wrote, already in Spanish. Not decided by accents: «La API ha
  // respondido algo inesperado.» has none.
  if (error.status === 0 || error.status === 200) return error.message

  if (typeof error.detail === 'string') {
    const found = BY_DETAIL.find(([pattern]) => pattern.test(error.detail as string))

    if (found) return found[1]
  }

  if (error.status === 422) return 'Alguno de los datos no es válido.'
  if (error.status >= 500) return 'La API ha fallado. Inténtalo de nuevo en un momento.'

  return 'No se ha podido completar la acción.'
}
