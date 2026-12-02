// A showcase of the design system with made-up content: colours, type and the
// pieces the screens are built from. Not part of the product.
//
// The address can ask for a state, to look at it directly:
//   ?theme=dark  ?section=test|timer|review|library  ?question=10
//   ?panel=open  ?confirm=1  ?time=45

import {
  AlertTriangle,
  Check,
  FileText,
  FolderClosed,
  LoaderCircle,
  Moon,
  Sun,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'

import { DocumentName } from '@/components/DocumentName'
import { QuestionCard } from '@/components/test/QuestionCard'
import { QuestionPanel } from '@/components/test/QuestionPanel'
import { ReviewedQuestion } from '@/components/test/ReviewedQuestion'
import { SubmitDialog } from '@/components/test/SubmitDialog'
import { Timer } from '@/components/test/Timer'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Progress } from '@/components/ui/progress'

const COLORS = [
  ['Fondo', 'bg-background text-foreground'],
  ['Tarjeta', 'bg-card text-card-foreground'],
  ['Principal', 'bg-primary text-primary-foreground'],
  ['Secundario', 'bg-secondary text-secondary-foreground'],
  ['Apagado', 'bg-muted text-muted-foreground'],
  ['Selección', 'bg-accent text-accent-foreground'],
  ['Acierto', 'bg-success text-success-foreground'],
  ['Acierto suave', 'bg-success-soft text-success'],
  ['Error', 'bg-destructive text-destructive-foreground'],
  ['Error suave', 'bg-destructive-soft text-destructive'],
  ['Duda', 'bg-warning text-warning-foreground'],
  ['Duda suave', 'bg-warning-soft text-warning'],
]

const OPTIONS = [
  { id: 1, content: 'Seis libros a la vez, sin excepciones.' },
  { id: 2, content: 'Cuatro libros y dos publicaciones periódicas.' },
  {
    id: 3,
    content: 'Seis libros, ampliables si ninguna otra persona los ha reservado.',
  },
]

const TOTAL = 10
const ANSWERED = [0, 1, 2, 3]
const FLAGGED = [2, 7]

function ask() {
  return new URLSearchParams(window.location.search)
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-4">
      <h2 className="text-xl font-semibold">{title}</h2>
      {children}
    </section>
  )
}

function ThemeToggle() {
  const [dark, setDark] = useState(ask().get('theme') === 'dark')

  document.documentElement.classList.toggle('dark', dark)

  return (
    <Button variant="outline" onClick={() => setDark(!dark)} aria-pressed={dark}>
      {dark ? <Sun aria-hidden /> : <Moon aria-hidden />}
      {dark ? 'Tema claro' : 'Tema oscuro'}
    </Button>
  )
}

function TestTaking() {
  const first = Math.min(TOTAL, Math.max(1, Number(ask().get('question') ?? 5)))
  const [current, setCurrent] = useState(first - 1)
  const [answers, setAnswers] = useState<(number | null)[]>(() =>
    Array.from({ length: TOTAL }, (_, i) => (ANSWERED.includes(i) ? 1 : null)),
  )
  const [flags, setFlags] = useState<boolean[]>(() =>
    Array.from({ length: TOTAL }, (_, i) => FLAGGED.includes(i)),
  )
  const [confirming, setConfirming] = useState(ask().get('confirm') === '1')
  const [submitted, setSubmitted] = useState(false)
  const items = answers.map((answer, i) => ({
    answered: answer !== null,
    flagged: flags[i],
  }))

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[1fr_auto]">
      <div className="min-w-0">
        <QuestionCard
          index={current}
          total={TOTAL}
          statement="Según el reglamento de la biblioteca, ¿cuántos libros puede tener en préstamo a la vez una persona socia?"
          options={OPTIONS}
          selectedId={answers[current]}
          flagged={flags[current]}
          timer={<Timer seconds={Number(ask().get('time') ?? 1476)} />}
          onSelect={(id) =>
            setAnswers(answers.map((a, i) => (i === current ? id : a)))
          }
          onFlag={() =>
            setFlags(flags.map((f, i) => (i === current ? !f : f)))
          }
          onGoTo={setCurrent}
          onReview={() => setConfirming(true)}
        />
      </div>
      <QuestionPanel
        items={items}
        current={current}
        onSelect={setCurrent}
        onSubmit={() => setConfirming(true)}
        defaultOpen={ask().get('panel') === 'open'}
      />
      <SubmitDialog
        open={confirming}
        onOpenChange={setConfirming}
        items={items}
        onGoTo={setCurrent}
        onConfirm={() => {
          setConfirming(false)
          setSubmitted(true)
        }}
      />
      <p role="status" className="text-success">
        {submitted ? 'Test entregado (solo en la muestra).' : ''}
      </p>
    </div>
  )
}

function Review() {
  const common = {
    options: [
      { id: 1, content: 'Quince días naturales.' },
      { id: 2, content: 'Veintiún días naturales.' },
      { id: 3, content: 'Treinta días hábiles.' },
    ],
    correctId: 2,
    explanation:
      'El plazo ordinario es de veintiún días naturales. Puede renovarse una sola vez, por diez días, si nadie ha reservado el libro.',
    sources: [
      {
        document_name: 'reglamento-biblioteca.pdf',
        page_numbers: [2],
        quote:
          'El plazo ordinario de préstamo es de veintiún días naturales.',
      },
    ],
    statement: '¿Cuál es el plazo ordinario de préstamo?',
  }

  return (
    <div className="flex flex-col gap-4">
      <ReviewedQuestion {...common} position={1} selectedId={1} />
      <ReviewedQuestion {...common} position={2} selectedId={2} />
      <ReviewedQuestion {...common} position={3} selectedId={null} />
    </div>
  )
}

function Library() {
  const documents = [
    {
      name: 'reglamento-biblioteca.pdf',
      detail: '12 páginas',
      badge: (
        <Badge className="bg-success-soft text-success">
          <Check aria-hidden /> Listo
        </Badge>
      ),
    },
    {
      name: 'ordenanza-de-ejemplo-con-un-nombre-muy-largo.pdf',
      detail: 'Extrayendo el texto…',
      badge: (
        <Badge variant="secondary">
          <LoaderCircle aria-hidden className="animate-spin" /> Procesando
        </Badge>
      ),
    },
    {
      name: 'escaneado.pdf',
      detail: 'El PDF no contiene texto.',
      badge: (
        <Badge className="bg-destructive-soft text-destructive">
          <AlertTriangle aria-hidden /> Error
        </Badge>
      ),
    },
  ]

  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <FolderClosed aria-hidden className="size-5" /> Tema 1 · Normativa
          </CardTitle>
        </CardHeader>
        <CardContent>
          <ul className="divide-y divide-border">
            {documents.map((document) => (
              <li
                key={document.name}
                className="flex flex-wrap items-center gap-3 py-3"
              >
                <FileText aria-hidden className="size-5 text-muted-foreground" />
                <div className="min-w-0 flex-1">
                  <DocumentName name={document.name} />
                  <p className="text-sm text-muted-foreground">
                    {document.detail}
                  </p>
                </div>
                {document.badge}
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Generando tu test…</CardTitle>
          <CardDescription>Puedes salir: aparecerá en Inicio.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <Progress value={60} aria-label="Preguntas listas" />
          <p className="tabular-nums" aria-live="polite">
            9 de 15 listas
          </p>
          <p className="flex gap-3 rounded-lg bg-warning-soft p-3 text-sm text-warning">
            <AlertTriangle aria-hidden className="size-5 shrink-0" />
            Este documento tiene pocos fragmentos: el test puede quedar
            incompleto.
          </p>
        </CardContent>
      </Card>
    </div>
  )
}

function Basics() {
  return (
    <>
      <Section title="Colores">
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {COLORS.map(([name, classes]) => (
            <li
              key={name}
              className={`rounded-lg border border-border p-4 ${classes}`}
            >
              <p className="font-medium">{name}</p>
              <p className="text-sm">Aa 0123</p>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Tipografía">
        <Card>
          <CardContent className="flex flex-col gap-3">
            <p className="text-3xl font-semibold">Nota: 6,67 sobre 10</p>
            <p className="text-2xl font-semibold">Mi biblioteca</p>
            <p className="text-xl font-semibold">Configurar el test</p>
            <p className="max-w-reading text-lg">
              Texto de lectura: preguntas, opciones y explicaciones. Líneas de
              longitud limitada e interlineado amplio para estudiar muchas horas
              sin cansar la vista. Diferencia bien 1, l, I, 0 y O.
            </p>
            <p>Texto de interfaz: menús, formularios y listas.</p>
            <p className="text-sm text-muted-foreground">
              Texto secundario: fechas, ayudas y fuentes.
            </p>
          </CardContent>
        </Card>
      </Section>

      <Section title="Botones y formularios">
        <div className="flex flex-wrap gap-3">
          <Button size="lg">Crear test</Button>
          <Button>Guardar</Button>
          <Button variant="secondary">Secundario</Button>
          <Button variant="outline">Cancelar</Button>
          <Button variant="ghost">Discreto</Button>
          <Button variant="destructive">Eliminar documento</Button>
          <Button disabled>Desactivado</Button>
        </div>
        <Card>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-2">
              <Label htmlFor="email">Correo electrónico</Label>
              <Input
                id="email"
                name="email"
                type="email"
                autoComplete="off"
                spellCheck={false}
                placeholder="nombre@ejemplo.com"
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="count">Número de preguntas</Label>
              <Input
                id="count"
                name="question_count"
                autoComplete="off"
                type="number"
                inputMode="numeric"
                defaultValue={200}
                aria-invalid
                aria-describedby="count-error"
              />
              <p id="count-error" className="text-sm text-destructive">
                El máximo para esta selección es 46.
              </p>
            </div>
          </CardContent>
        </Card>
      </Section>
    </>
  )
}

const SECTIONS: [string, string, ReactNode][] = [
  ['library', 'Biblioteca y generación', <Library key="library" />],
  ['test', 'Resolver un test', <TestTaking key="test" />],
  [
    'timer',
    'Temporizador',
    <Card key="timer">
      <CardContent className="flex flex-col items-start gap-3">
        <Timer seconds={1476} />
        <Timer seconds={299} />
        <Timer seconds={45} />
        <Timer seconds={0} />
      </CardContent>
    </Card>,
  ],
  ['review', 'Revisión', <Review key="review" />],
]

export function DesignSample() {
  const only = ask().get('section')
  const shown = SECTIONS.filter(([id]) => !only || id === only)

  return (
    <main className="mx-auto flex max-w-5xl flex-col gap-10 px-4 py-8">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold">
            <span translate="no">OpoML</span> · sistema de diseño
          </h1>
          <p className="text-muted-foreground">
            Página de muestra con contenido inventado.
          </p>
        </div>
        <ThemeToggle />
      </header>

      {!only && <Basics />}

      {shown.map(([id, title, content]) => (
        <Section key={id} title={title}>
          {content}
        </Section>
      ))}
    </main>
  )
}
