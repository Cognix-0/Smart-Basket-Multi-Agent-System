import { useEffect, useState } from 'react'
import { ApiError, changePlan, makePlan, readPlan, type Answers, type Change, type Item, type Plan, type Question } from './api'

export type View = 'start' | 'ask' | 'plan' | 'list'
export type Line = { mine: boolean; text: string }

export const QUESTIONS: { key: Question; ask: string; hint: string; label: string; by: number; min: number; max: number }[] = [
  { key: 'people', ask: 'How many people are you cooking for?', hint: 'Count children too.', label: 'People eating', by: 1, min: 1, max: 20 },
  { key: 'days', ask: 'How many days should I plan?', hint: 'Up to 7 days.', label: 'Days to plan', by: 1, min: 1, max: 7 },
  { key: 'budget', ask: 'What can you spend on food?', hint: 'For all the days together.', label: 'Money to spend', by: 500, min: 500, max: 50000 },
]

export const rupees = (n: number) => 'Rs. ' + Math.round(n).toLocaleString('en-US')
export const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`
export const family = (a: Answers) => `${count(a.people, 'person', 'people')}, ${count(a.days, 'day', 'days')}`

export function amount({ name, quantity, unit }: Item) {
  if (unit === 'kg') return `${name}, ${quantity < 1 ? `${Math.round(quantity * 1000)} g` : `${quantity} kg`}`
  return `${name}, ${unit === 'packet' ? count(quantity, 'packet', 'packets') : quantity}`
}

const saved = {
  read: <T,>(key: string, fallback: T): T => {
    try {
      return JSON.parse(localStorage.getItem(key) ?? '') as T
    } catch {
      return fallback
    }
  },
  write: (key: string, value: unknown) => localStorage.setItem(key, JSON.stringify(value)),
}

export function usePlanner() {
  const [view, setView] = useState<View>('start')
  const [step, setStep] = useState(0)
  const [answers, setAnswers] = useState<Answers>({ people: 4, days: 4, budget: 6000 })
  const [avoid, setAvoid] = useState<string[]>([])
  const [plan, setPlan] = useState<Plan | null>(null)
  const [talk, setTalk] = useState<Line[]>([])
  const [busy, setBusy] = useState<'making' | 'changing' | null>(null)
  const [note, setNote] = useState('')
  // Ticks hold the amount too, so "Rice, 2 kg" unticks itself if the plan now needs 3 kg.
  const [ticked, setTicked] = useState<string[]>(() => saved.read('sm_ticked', []))

  useEffect(() => {
    const id = saved.read<string | null>('sm_plan', null)
    if (!id) return
    readPlan(id).then(
      (found) => {
        open(found)
        setTalk([{ mine: false, text: found.reply }])
      },
      (error: ApiError) => error.status === 404 && localStorage.removeItem('sm_plan'),
    )
  }, [])

  useEffect(() => saved.write('sm_ticked', ticked), [ticked])

  function open(next: Plan) {
    setPlan(next)
    setAnswers(next.answers)
    setAvoid(next.avoid)
    setView('plan')
    saved.write('sm_plan', next.id)
  }

  async function make(body: Parameters<typeof makePlan>[0]) {
    setBusy('making')
    setNote('')
    try {
      const result = await makePlan(body)
      if ('missing' in result) {
        setAnswers((now) => ({ ...now, ...result.answers }))
        setAvoid(result.avoid)
        setStep(QUESTIONS.findIndex((q) => q.key === result.missing[0]))
        setNote(`I still need to know: ${QUESTIONS.filter((q) => result.missing.includes(q.key)).map((q) => q.label.toLowerCase()).join(', ')}.`)
        setView('ask')
      } else {
        setTicked([])
        setTalk([{ mine: false, text: result.reply }])
        open(result)
      }
    } catch (error) {
      setNote((error as Error).message)
    } finally {
      setBusy(null)
    }
  }

  async function change(what: Change, said?: string) {
    if (!plan || busy) return
    setBusy('changing')
    // A changed meal means the meals are not settled any more, so the list closes.
    setView('plan')
    if (said) setTalk((now) => [...now, { mine: true, text: said }])
    let reply: string
    try {
      const next = await changePlan(plan.id, what)
      open(next)
      reply = next.reply
    } catch (error) {
      reply = (error as Error).message
    }
    setTalk((now) => [...now, { mine: false, text: reply }])
    setBusy(null)
  }

  const answer = (key: Question, by: number) => {
    const { min, max } = QUESTIONS.find((q) => q.key === key)!
    setAnswers((now) => ({ ...now, [key]: Math.min(max, Math.max(min, now[key] + by)) }))
    setView((now) => (now === 'ask' ? now : 'start'))
  }

  const tick = (label: string) =>
    setTicked((now) => (now.includes(label) ? now.filter((x) => x !== label) : [...now, label]))

  return {
    view, step, answers, plan, talk, busy, note, ticked,
    setView, setStep, answer, change, tick,
    makeFromAnswers: () => make({ ...answers, avoid }),
    makeFromMessage: (message: string) => make({ message }),
  }
}
export type Planner = ReturnType<typeof usePlanner>
