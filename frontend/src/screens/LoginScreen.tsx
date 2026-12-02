import { Eye, EyeOff, LoaderCircle } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { Navigate, useLocation } from 'react-router'

import { ThemeButton } from '@/appearance/ThemeButton'
import { useAuth } from '@/auth/context'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
} from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

type Errors = { email?: string; password?: string; form?: string }

export function LoginScreen() {
  const { status, signIn } = useAuth()
  const location = useLocation()
  const [errors, setErrors] = useState<Errors>({})
  const [sending, setSending] = useState(false)
  const [visible, setVisible] = useState(false)
  const emailInput = useRef<HTMLInputElement>(null)
  const passwordInput = useRef<HTMLInputElement>(null)

  // Once signed in (now or already), go where the user wanted to go.
  if (status === 'signed-in') {
    const from = (location.state as { from?: string } | null)?.from

    return <Navigate to={from ?? '/'} replace />
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    const email = emailInput.current!.value.trim()
    const password = passwordInput.current!.value
    const found: Errors = {
      email: email ? undefined : 'Escribe tu correo.',
      password: password ? undefined : 'Escribe tu contraseña.',
    }

    setErrors(found)

    if (found.email) return emailInput.current!.focus()
    if (found.password) return passwordInput.current!.focus()

    setSending(true)
    const failure = await signIn(email, password)

    if (failure) {
      setErrors({ form: failure })
      setSending(false)
    }
  }

  return (
    <main className="mx-auto flex min-h-svh max-w-md flex-col justify-center gap-4 px-4 py-8">
      <div className="flex justify-end">
        <ThemeButton />
      </div>
      <Card className="shadow-card">
        <CardHeader className="gap-2">
          <h1 className="text-2xl font-semibold">
            Entra en <span translate="no">OpoML</span>
          </h1>
          <CardDescription>
            Las cuentas las crea el administrador.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form noValidate onSubmit={submit} className="flex flex-col gap-4">
            {errors.form && (
              <p
                role="alert"
                className="rounded-lg bg-destructive-soft p-3 text-destructive"
              >
                {errors.form}
              </p>
            )}
            <div className="flex flex-col gap-2">
              <Label htmlFor="email">Correo electrónico</Label>
              <Input
                ref={emailInput}
                id="email"
                name="email"
                type="email"
                autoComplete="email"
                spellCheck={false}
                aria-invalid={errors.email ? true : undefined}
                aria-describedby={errors.email ? 'email-error' : undefined}
              />
              {errors.email && (
                <p id="email-error" className="text-sm text-destructive">
                  {errors.email}
                </p>
              )}
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="password">Contraseña</Label>
              <div className="flex gap-2">
                <Input
                  ref={passwordInput}
                  id="password"
                  name="password"
                  type={visible ? 'text' : 'password'}
                  autoComplete="current-password"
                  aria-invalid={errors.password ? true : undefined}
                  aria-describedby={
                    errors.password ? 'password-error' : undefined
                  }
                />
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  aria-label="Mostrar la contraseña"
                  aria-pressed={visible}
                  onClick={() => setVisible(!visible)}
                >
                  {visible ? <EyeOff aria-hidden /> : <Eye aria-hidden />}
                </Button>
              </div>
              {errors.password && (
                <p id="password-error" className="text-sm text-destructive">
                  {errors.password}
                </p>
              )}
            </div>
            <Button type="submit" size="lg" disabled={sending}>
              {sending && <LoaderCircle aria-hidden className="animate-spin" />}
              {sending ? 'Entrando…' : 'Entrar'}
            </Button>
          </form>
        </CardContent>
      </Card>
    </main>
  )
}
