export type Answers = { people: number; days: number; budget: number }
export type Question = keyof Answers

export type Meal = {
  day: number
  day_name: string
  name: string
  description: string
  minutes: number
  foods: string[]
}
export type Item = { name: string; quantity: number; unit: string; cost: number }
export type Shop = { name: string; total: number; items: Item[] }
export type Step = { agent: string; summary: string; duration_ms: number; ai_used: boolean }

export type Plan = {
  id: string
  reply: string
  answers: Answers
  avoid: string[]
  total: number
  meals: Meal[]
  shops: Shop[]
  not_sold: string[]
  trace: Step[]
}
export type Missing = { missing: Question[]; answers: Partial<Answers>; avoid: string[] }
export type Change = { message: string } | { day: number } | { avoid: string } | { cheaper: true }
export type Price = { shop_name: string; product_name: string; price_per_unit: number; available: boolean }

/** A random id for this browser. The backend uses it to keep plans private. */
function ownerToken() {
  const key = 'sm_owner_token'
  let token = localStorage.getItem(key)
  if (!token) {
    token = Array.from(crypto.getRandomValues(new Uint8Array(24)), (n) => n.toString(16).padStart(2, '0')).join('')
    localStorage.setItem(key, token)
  }
  return token
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

async function call<T>(path: string, body?: object): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, {
      method: body ? 'POST' : 'GET',
      headers: { 'Content-Type': 'application/json', 'X-Owner-Token': ownerToken() },
      body: body && JSON.stringify(body),
    })
  } catch {
    throw new ApiError('I cannot reach the kitchen. Check your internet and try again.', 0)
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    // FastAPI sends a list of field errors for bad input, which means nothing to a family.
    const detail = typeof data?.detail === 'string' ? data.detail : 'Something went wrong. Please try again.'
    throw new ApiError(detail, response.status)
  }
  return data as T
}

export const makePlan = (body: (Answers & { avoid: string[] }) | { message: string }) => call<Plan | Missing>('/api/plans', body)
export const readPlan = (id: string) => call<Plan>(`/api/plans/${id}`)
export const changePlan = (id: string, change: Change) => call<Plan>(`/api/plans/${id}/change`, change)
export const readPrices = () => call<Price[]>('/prices')
