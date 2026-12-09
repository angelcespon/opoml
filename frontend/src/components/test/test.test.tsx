// @vitest-environment jsdom
// Behaviour of the pieces used to take and review a test.

import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, test, vi } from 'vitest'

import { QuestionCard } from './QuestionCard'
import { QuestionPanel } from './QuestionPanel'
import { ReviewedQuestion } from './ReviewedQuestion'
import { SubmitDialog } from './SubmitDialog'
import { Timer } from './Timer'
import { formatTime, timeLevel } from './time'

beforeAll(() => {
  // jsdom has no ResizeObserver and Radix asks for one.
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  )
})
afterEach(cleanup)

const items = [
  { answered: true, flagged: false },
  { answered: false, flagged: false },
  { answered: true, flagged: true },
  { answered: false, flagged: true },
]

const OPTIONS = [
  { id: 1, content: 'uno' },
  { id: 2, content: 'dos' },
  { id: 3, content: 'tres' },
]

describe('timer', () => {
  test.each([
    [301, 'normal'], [300, 'low'], [61, 'low'], [60, 'critical'],
    [1, 'critical'], [0, 'over'],
  ])('%i seconds is %s', (seconds, level) => {
    expect(timeLevel(seconds)).toBe(level)
  })

  test.each([
    [1476, '24:36'], [59, '00:59'], [0, '00:00'], [-3, '00:00'],
    [3900, '1:05:00'],
  ])('%i seconds reads %s', (seconds, text) => {
    expect(formatTime(seconds)).toBe(text)
  })

  test('says in words, and announces once, that time is running out', () => {
    const { rerender } = render(<Timer seconds={600} />)
    const polite = screen.getByRole('status')
    const urgent = screen.getByRole('alert')
    expect([polite.textContent, urgent.textContent]).toEqual(['', ''])

    rerender(<Timer seconds={299} />)
    expect(screen.getByText('Poco tiempo')).toBeTruthy()
    expect(polite.textContent).toBe('Quedan menos de 5 minutos.')

    rerender(<Timer seconds={298} />)
    expect(polite.textContent).toBe('Quedan menos de 5 minutos.')

    rerender(<Timer seconds={45} />)
    expect(screen.getByText('Último minuto')).toBeTruthy()
    expect(urgent.textContent).toBe('Queda menos de un minuto.')
    expect(screen.getByRole('timer').textContent).toBe('00:45')
  })
})

describe('question', () => {
  function card(index: number) {
    const onGoTo = vi.fn()
    const onReview = vi.fn()
    render(
      <QuestionCard
        index={index} total={3} statement="¿?" options={OPTIONS}
        selectedId={null} flagged={false} onSelect={() => {}}
        onFlag={() => {}} onGoTo={onGoTo} onReview={onReview}
      />,
    )
    return { onGoTo, onReview }
  }

  test('moves to the next question before the last one', () => {
    const { onGoTo } = card(0)
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }))
    expect(onGoTo).toHaveBeenCalledWith(1)
    expect(screen.queryByText('Revisar y entregar')).toBeNull()
  })

  test('a long statement is not balanced: the base style balances every h2, which cuts it short', () => {
    card(0)

    expect(screen.getByRole('heading', { level: 2 }).className).toContain('text-pretty')
  })

  test('«Quitar respuesta» is recognisable as a button: it has a border and an icon', () => {
    card(0)

    const button = screen.getByRole('button', { name: 'Quitar respuesta' })

    // Not the borderless ghost style, which reads as plain text.
    expect(button.className).toContain('border-border')
    expect(button.querySelector('svg')).not.toBeNull()
  })

  test('the last question offers to review and submit instead', () => {
    const { onGoTo, onReview } = card(2)
    expect(screen.queryByRole('button', { name: 'Siguiente' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Revisar y entregar' }))
    expect(onReview).toHaveBeenCalled()
    expect(onGoTo).not.toHaveBeenCalled()
  })
})

describe('submitting', () => {
  function dialog(list = items) {
    const calls = { onConfirm: vi.fn(), onGoTo: vi.fn(), onOpenChange: vi.fn() }
    render(<SubmitDialog open items={list} {...calls} />)
    return calls
  }

  test('lists the unanswered and the doubtful questions', () => {
    dialog()
    expect(screen.getByText('Sin contestar: 2')).toBeTruthy()
    expect(screen.getByText('Dudosas: 2')).toBeTruthy()
    const jumps = screen
      .getAllByRole('button', { name: /Ir a la pregunta/ })
      .map((button) => button.textContent)
    expect(jumps).toEqual(['2', '4', '3', '4'])
  })

  test('submits only when confirmed', () => {
    const calls = dialog()
    fireEvent.click(screen.getByRole('button', { name: 'Seguir revisando' }))
    expect(calls.onConfirm).not.toHaveBeenCalled()
    expect(calls.onOpenChange).toHaveBeenCalledWith(false)
    fireEvent.click(screen.getByRole('button', { name: 'Entregar test' }))
    expect(calls.onConfirm).toHaveBeenCalledTimes(1)
  })

  test('jumps to a pending question', () => {
    const calls = dialog()
    fireEvent.click(screen.getAllByRole('button', { name: /pregunta 2/ })[0])
    expect(calls.onGoTo).toHaveBeenCalledWith(1)
    expect(calls.onOpenChange).toHaveBeenCalledWith(false)
    expect(calls.onConfirm).not.toHaveBeenCalled()
  })

  test('starts with the focus on the safe choice', () => {
    dialog()
    expect(document.activeElement?.textContent).toBe('Seguir revisando')
  })

  test('says so when everything is answered', () => {
    dialog([{ answered: true, flagged: false }])
    expect(screen.getByText('Has contestado todas las preguntas.')).toBeTruthy()
  })
})

describe('panel', () => {
  test('collapses and never submits by itself', () => {
    const onSubmit = vi.fn()
    render(
      <QuestionPanel
        items={items} current={0} onSelect={() => {}} onSubmit={onSubmit}
      />,
    )
    const toggle = screen.getByRole('button', { name: /Panel de preguntas/ })
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    // Submitting stays in reach with the panel closed.
    expect(
      screen.getByRole('button', { name: 'Entregar' }).closest('#question-panel'),
    ).toBeNull()
    fireEvent.click(toggle)
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    expect(
      screen.getByRole('button', { name: 'Pregunta 3, contestada, dudosa' }),
    ).toBeTruthy()
    expect(onSubmit).not.toHaveBeenCalled()
  })
})

describe('review', () => {
  function reviewed(selectedId: number | null) {
    render(
      <ReviewedQuestion
        position={1} statement="¿?" options={OPTIONS} selectedId={selectedId}
        correctId={2} explanation="porque sí" sources={[]}
      />,
    )
    return screen.getAllByRole('listitem')
  }

  test('a long statement is not balanced: the base style balances every h3, which cuts it short', () => {
    reviewed(1)

    expect(screen.getByRole('heading', { level: 3 }).className).toContain('text-pretty')
  })

  test('a doubtful question says so inside its card, and only then', () => {
    const { rerender } = render(
      <ReviewedQuestion
        position={1} statement="¿?" options={OPTIONS} selectedId={1}
        correctId={2} explanation="porque sí" sources={[]} flagged
      />,
    )

    const note = screen.getByText('Marcaste esta pregunta como dudosa.')

    expect(note.closest('[data-slot="card"]')).not.toBeNull()

    rerender(
      <ReviewedQuestion
        position={1} statement="¿?" options={OPTIONS} selectedId={1}
        correctId={2} explanation="porque sí" sources={[]}
      />,
    )
    expect(screen.queryByText('Marcaste esta pregunta como dudosa.')).toBeNull()
  })

  test('shows every option, marking the right one and yours', () => {
    const [first, second, third] = reviewed(1)
    expect(first.textContent).toBe('Tu respuestauno')
    expect(second.textContent).toBe('Respuesta correctados')
    expect(third.textContent).toBe('tres')
    expect(third.className).toContain('text-muted-foreground')
    expect(screen.getByText('Incorrecta')).toBeTruthy()
  })

  test('a right answer and a blank one', () => {
    expect(reviewed(2)[1].textContent).toBe('Respuesta correcta (la tuya)dos')
    expect(screen.getByText('Correcta')).toBeTruthy()
    cleanup()
    expect(reviewed(null)[1].textContent).toBe('Respuesta correctados')
    expect(screen.getByText('Sin contestar')).toBeTruthy()
  })
})
