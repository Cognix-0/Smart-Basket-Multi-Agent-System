import { useEffect, useRef, type FormEvent, type ReactNode } from 'react'
import logo from './logo.webp'
import type { Meal } from './api'
import { amount, rupees, type Planner } from './usePlanner'

const Icon = ({ d, size = 24 }: { d: string; size?: number }) => (
  <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
    <path d={d} />
  </svg>
)
const SEND = 'M5 12h14M13 6l6 6-6 6'
const BACK = 'M15 5l-7 7 7 7'
const SWAP = 'M4 9h14M14 5l4 4-4 4M20 15H6M10 19l-4-4 4-4'

export const Logo = ({ height }: { height: number }) => <img src={logo} alt="SathiMalla" height={height} width={Math.round(height * 2.65)} />
export const Weave = () => <div className="weave" aria-hidden="true"><i /><i /></div>
export const Back = ({ label, onClick }: { label: string; onClick: () => void }) => (
  <button type="button" className="back" aria-label={label} onClick={onClick}><Icon d={BACK} /></button>
)

/** Moves focus to the new screen's title, so a screen reader says where you are. */
export function Title({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null)
  useEffect(() => ref.current?.focus({ preventScroll: true }), [])
  return <h1 ref={ref} tabIndex={-1}>{children}</h1>
}

export function SayBox({ id, label, showLabel, placeholder, disabled, onSay }: {
  id: string
  label: string
  showLabel?: boolean
  placeholder: string
  disabled: boolean
  onSay: (text: string) => void
}) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const box = event.currentTarget.elements.namedItem('say') as HTMLInputElement
    const text = box.value.trim()
    if (!text) return
    box.value = ''
    onSay(text)
  }
  return (
    <form className="say" onSubmit={submit}>
      <label htmlFor={id} className={showLabel ? '' : 'hidden'}>{label}</label>
      <div>
        <input id={id} name="say" autoComplete="off" maxLength={2000} placeholder={placeholder} />
        <button type="submit" aria-label="Send" disabled={disabled}><Icon d={SEND} size={26} /></button>
      </div>
    </form>
  )
}

const FOOD_COLOURS: Record<string, string> = {
  Chicken: '#B5531C', 'Soya Meat': '#8E5A2B', Egg: '#F6B73C', Dhal: '#F2B632', Potato: '#E3B95B',
  Tomato: '#E5432F', Carrot: '#F07F2E', Beans: '#3E9C5B', Fish: '#8FA9B8', 'Canned Fish': '#8FA9B8', 'Dried Fish': '#B08D57', 'Dried Sprats': '#B9B2A3', Okra: '#5B9A4A',
  Pumpkin: '#EF8A2B', Brinjal: '#6B3F73', Cabbage: '#B9D48B', Leeks: '#7FB069', Papadam: '#F1D28A', Cheese: '#F8D66D', Coconut: '#E9E2D2', 'Green Chili': '#2E7D46',
}
const RIMS = ['#F3E3D0', '#DDEBE2', '#F6DFC4', '#E3E6EE']
const SPOTS = [[21, 23, 8], [35, 32, 7], [34, 20, 5], [21, 36, 5], [29, 28, 4]]

/** A small bowl coloured by what is really in the dinner. */
function Bowl({ meal }: { meal: Meal }) {
  const colours = meal.foods.map((food) => FOOD_COLOURS[food]).filter(Boolean)
  return (
    <svg className="bowl" aria-hidden="true" viewBox="0 0 56 56">
      <circle cx="28" cy="28" r="27" fill={RIMS[(meal.day - 1) % RIMS.length]} />
      <circle cx="28" cy="28" r="20" fill={meal.foods.includes('Noodles') ? '#F7E7BE' : '#FBF6EA'} />
      <path d="M28 8a20 20 0 0 1 0 40z" fillOpacity="0.07" />
      {SPOTS.slice(0, colours.length).map(([cx, cy, r], i) => <circle key={i} cx={cx} cy={cy} r={r} fill={colours[i]} />)}
    </svg>
  )
}

export function Meals({ app }: { app: Planner }) {
  return (
    <ul className="meals">
      {app.plan!.meals.map((meal) => (
        <li key={meal.day}>
          <Bowl meal={meal} />
          <div><span>{meal.day_name}</span><strong>{meal.name}</strong>{meal.name.startsWith('Rice and ') && <small>{meal.description}</small>}</div>
          <button type="button" className="swap" aria-label={`Swap ${meal.day_name}`} disabled={!!app.busy} onClick={() => app.change({ day: meal.day }, `Swap ${meal.day_name}`)}>
            <Icon d={SWAP} size={20} /><span>Swap</span>
          </button>
        </li>
      ))}
    </ul>
  )
}

export function Budget({ app }: { app: Planner }) {
  const { total, answers } = app.plan!
  const left = answers.budget - total
  return (
    <div className="budget">
      <p><strong>{rupees(total)}</strong> of {rupees(answers.budget)}. <span>{left < -100 ? `${rupees(-left)} over your budget.` : left < 0 ? `Only ${rupees(-left)} over.` : `You have ${rupees(left)} left.`}</span></p>
      <div className="bar" aria-hidden="true"><i className={left < -100 ? 'over' : ''} style={{ width: `${Math.min(100, (total / answers.budget) * 100)}%` }} /></div>
    </div>
  )
}

export function Chips({ app }: { app: Planner }) {
  return (
    <div className="chips">
      <button type="button" disabled={!!app.busy} onClick={() => app.change({ avoid: 'Chicken' }, 'No chicken')}>No chicken</button>
      <button type="button" disabled={!!app.busy} onClick={() => app.change({ avoid: 'Egg' }, 'No egg')}>No egg</button>
      <button type="button" disabled={!!app.busy} onClick={() => app.change({ cheaper: true }, 'Cheaper')}>Cheaper</button>
    </div>
  )
}

export function listSummary({ plan, ticked }: Planner) {
  const items = plan!.shops.flatMap((shop) => shop.items)
  const left = items.filter((item) => !ticked.includes(amount(item)))
  if (!left.length) return 'All done. Everything is in the bag.'
  return `${left.length} of ${items.length} items to buy, ${rupees(left.reduce((sum, item) => sum + item.cost, 0))}`
}

export function ShoppingList({ app }: { app: Planner }) {
  const { shops, not_sold } = app.plan!
  return (
    <div className="list">
      {shops.map((shop) => (
        <section key={shop.name}>
          <header><h3>{shop.name}</h3><span>{rupees(shop.total)}</span></header>
          {shop.items.map((item) => {
            const label = amount(item)
            return (
              <label key={item.name}>
                <input type="checkbox" checked={app.ticked.includes(label)} onChange={() => app.tick(label)} />
                <span>{label}</span><span>{rupees(item.cost)}</span>
              </label>
            )
          })}
        </section>
      ))}
      <p className="tip">
        {not_sold.length > 0 && `No shop has a price for ${not_sold.join(', ')} today. `}
        Salt, oil and other small things are not on this list. Check that you have them at home.
      </p>
    </div>
  )
}
