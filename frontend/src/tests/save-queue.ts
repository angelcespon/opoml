// Saves what the user chooses, one request at a time per question.
//
// Why one at a time: if two PUTs of the same question travelled together, the
// network could deliver them in the other order and the server would keep the
// OLDER choice while the screen shows the newer one. Here the second request
// is not sent until the first has answered, so the last choice is always the
// last one the server hears. Choices made while one is in flight collapse into
// the latest («A, B, C» while A travels sends A and then C).
//
// If saving fails, the screen goes back to what the server has and the
// question is marked as «not saved» until the user touches it again.

type Entry<V> = {
  wanted: V // what the user chose last
  confirmed: V // what the server has
  running: boolean
  failed: boolean
}

export class SaveQueue<V> {
  private entries = new Map<number, Entry<V>>()
  private listeners = new Set<() => void>()
  private waiters: (() => void)[] = []
  private halted = false
  private version = 0

  private send: (key: number, value: V) => Promise<void>
  private onError: (key: number, error: unknown) => void

  /** `onError` is called with every failure; it may call `halt()`. */
  constructor(
    send: (key: number, value: V) => Promise<void>,
    onError: (key: number, error: unknown) => void = () => {},
  ) {
    this.send = send
    this.onError = onError
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)

    return () => {
      this.listeners.delete(listener)
    }
  }

  getVersion = () => this.version

  /** What to show: the user's last choice, or `known` if nothing was chosen. */
  value(key: number, known: V): V {
    return this.entries.get(key)?.wanted ?? known
  }

  failedKeys(): number[] {
    return [...this.entries].filter(([, entry]) => entry.failed).map(([key]) => key)
  }

  busy(): boolean {
    return [...this.entries.values()].some((entry) => entry.running)
  }

  /** `known` is what the server has for this key; used the first time. */
  set(key: number, value: V, known: V) {
    if (this.halted) return

    const entry = this.entries.get(key) ?? {
      wanted: known,
      confirmed: known,
      running: false,
      failed: false,
    }

    this.entries.set(key, entry)
    entry.wanted = value
    entry.failed = false

    if (entry.running) this.emit()
    else void this.pump(entry, key)
  }

  /** Stops sending: the test is over (or gone). Nothing is retried. */
  halt() {
    this.halted = true
  }

  /** Resolves when nothing is in flight. Does not say whether it all worked:
   * look at `failedKeys()`. */
  settled(): Promise<void> {
    return this.busy() ? new Promise((resolve) => this.waiters.push(resolve)) : Promise.resolve()
  }

  private async pump(entry: Entry<V>, key: number) {
    entry.running = true
    this.emit()

    while (!this.halted && entry.wanted !== entry.confirmed) {
      const sending = entry.wanted

      try {
        await this.send(key, sending)
        entry.confirmed = sending
      } catch (error) {
        this.onError(key, error)

        if (this.halted) break

        // The user chose something else meanwhile: that choice is next.
        if (entry.wanted !== sending) continue

        entry.wanted = entry.confirmed
        entry.failed = true
        break
      }

      this.emit()
    }

    entry.running = false
    this.emit()
  }

  private emit() {
    this.version += 1
    this.listeners.forEach((listener) => listener())

    if (!this.busy()) {
      const waiting = this.waiters

      this.waiters = []
      waiting.forEach((resolve) => resolve())
    }
  }
}
