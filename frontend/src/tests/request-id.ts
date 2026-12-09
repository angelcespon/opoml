// The id that makes POST /practices safe to repeat (client_request_id).
//
// Rules, which the server relies on:
//  - the SAME id when the same request is retried because no answer arrived
//    (network error, timeout, 5xx): the server returns the test it created;
//  - a NEW id after any answer that refused the request (4xx, notably 422 and
//    429), because what is asked for changes;
//  - a NEW id whenever the body differs: the server answers 409 to the same id
//    with another body.

export function newRequestId(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID()

  // crypto.randomUUID only exists on secure pages (https or localhost); a
  // phone opening the dev server over http needs this.
  const bytes = crypto.getRandomValues(new Uint8Array(16))

  bytes[6] = (bytes[6] & 0x0f) | 0x40 // version 4
  bytes[8] = (bytes[8] & 0x3f) | 0x80 // variant

  const hex = [...bytes].map((byte) => byte.toString(16).padStart(2, '0')).join('')

  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}

type Attempt = { body: string; id: string }

/** Remembers the last attempt so a retry can reuse its id. */
export class RequestIds {
  private last: Attempt | null = null

  /** The id for this body: the previous one if it is the same request. */
  idFor(body: string): string {
    if (this.last?.body !== body) this.last = { body, id: newRequestId() }

    return this.last.id
  }

  /** The server answered (not a network failure): the next try is a new one. */
  answered(status: number) {
    if (status >= 400 && status < 500) this.last = null
  }
}
