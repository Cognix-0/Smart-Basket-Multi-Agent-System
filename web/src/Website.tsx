import { useEffect, useRef, useState } from 'react'
import { readPrices, type Price } from './api'
import bag from './bag.svg'
import { Budget, Chips, Logo, Meals, SayBox, ShoppingList, Weave, listSummary } from './parts'
import { QUESTIONS, family, rupees, type Planner } from './usePlanner'

export function Website({ app }: { app: Planner }) {
  const showPlan = app.plan && (app.view === 'plan' || app.view === 'list')
  const result = useRef<HTMLElement>(null)
  const waiting = useRef(false)
  useEffect(() => {
    // Jump to the plan only after the family pressed the button, not on every refresh.
    if (app.busy === 'making') waiting.current = true
    else if (waiting.current && showPlan) {
      waiting.current = false
      result.current?.scrollIntoView({ block: 'start' })
    }
  }, [app.busy, showPlan])

  return (
    <>
      <div className="dark">
        <Nav />
        <div className="wrap hero">
          <div>
            <h1>What does your family need this week?</h1>
            <p>Tell us who is eating and what you can spend. You get the meals, the shopping list and where to buy it.</p>
            <div className="card">
              {QUESTIONS.map(({ key, label, by }) => (
                <div className="stepper" key={key}>
                  <span>{label}</span>
                  <button type="button" aria-label={`Less: ${label}`} disabled={!!app.busy} onClick={() => app.answer(key, -by)}>−</button>
                  <output>{key === 'budget' ? rupees(app.answers.budget) : app.answers[key]}</output>
                  <button type="button" aria-label={`More: ${label}`} disabled={!!app.busy} onClick={() => app.answer(key, by)}>+</button>
                </div>
              ))}
              <button type="button" className="main" disabled={!!app.busy} onClick={app.makeFromAnswers}>
                {app.busy === 'making' ? 'Planning your dinners…' : 'Plan our week'}
              </button>
            </div>
            <SayBox id="own" label="Or type it your way" showLabel placeholder="Dinner for 5, 4 days, Rs. 6,000" disabled={!!app.busy} onSay={app.makeFromMessage} />
            <p role="status" className="note">
              {app.busy === 'making' ? 'Choosing meals and checking shop prices. This can take a minute.' : app.note && `${app.note} ${app.view === 'ask' ? 'Set it above, then press Plan our week.' : ''}`}
            </p>
          </div>
          <img className="bag" src={bag} alt="" />
        </div>
      </div>
      <Weave />
      {showPlan && <Result app={app} ref={result} />}
      <Compare />
      <Footer />
    </>
  )
}

function Result({ app, ref }: { app: Planner; ref: React.Ref<HTMLElement> }) {
  return (
    <section className="wrap result" ref={ref}>
      <header>
        <div><h2>Your dinners are ready</h2><p>{family(app.plan!.answers)}</p></div>
        <Budget app={app} />
      </header>
      <div className="columns">
        <Meals app={app} />
        {app.view === 'plan' ? (
          <div className="side">
            <div className="chat dark">
              <h3>Change anything you like</h3>
              <div role="log">
                {app.talk.slice(-4).map((line, i) => <p key={i} className={line.mine ? 'mine' : ''}>{line.text}</p>)}
                {app.busy === 'changing' && <p>Changing your plan…</p>}
              </div>
              <Chips app={app} />
              <SayBox id="change" label="Tell us what to change" placeholder="Tell us what to change" disabled={!!app.busy} onSay={(message) => app.change({ message }, message)} />
            </div>
            <button type="button" className="main" disabled={!!app.busy} onClick={() => app.setView('list')}>Make my shopping list</button>
          </div>
        ) : (
          <div className="side">
            <header>
              <div><h3>Shopping list</h3><p role="status">{listSummary(app)}</p></div>
              <button type="button" className="swap" onClick={() => app.setView('plan')}>Change meals</button>
            </header>
            <ShoppingList app={app} />
          </div>
        )}
      </div>
    </section>
  )
}

const FOODS = ['Rice', 'Onion', 'Tomato']
const SHOPS = ['Keells Galle', 'Galle Saturday Pola']

/** Today's prices from the database, so this can never disagree with the plans. */
function Compare() {
  const [prices, setPrices] = useState<Price[]>([])
  useEffect(() => { readPrices().then(setPrices, () => {}) }, [])
  const price = (shop: string, food: string) => prices.find((p) => p.available && p.shop_name === shop && p.product_name === food)?.price_per_unit
  const [shop, pola] = SHOPS.map((name) => FOODS.map((food) => price(name, food)))
  if (![...shop, ...pola].every((p) => p !== undefined)) return null
  const totals = [shop, pola].map((list) => (list as number[]).reduce((a, b) => a + b, 0))
  if (totals[1] >= totals[0]) return null
  return (
    <section className="soft">
      <div className="wrap compare">
        <div>
          <h2>The same three things cost {rupees(totals[0] - totals[1])} less at the pola</h2>
          <p>SathiMalla checks each shop for you and tells you where to buy what.</p>
        </div>
        <div>
          {SHOPS.map((name, i) => <div key={name}><span>{name}</span><strong className={i ? 'clay' : ''} style={{ width: `${(totals[i] / totals[0]) * 100}%` }}>{rupees(totals[i])}</strong></div>)}
          <dl>{FOODS.map((food, i) => <div key={food}><dt>{food}</dt><dd>{rupees(shop[i]!)} or <b>{rupees(pola[i]!)}</b></dd></div>)}</dl>
          <p>1 kg of each. Demo prices, not live ones.</p>
        </div>
      </div>
    </section>
  )
}

export const Nav = () => (
  <header className="wrap nav"><a href="#"><Logo height={60} /></a><a href="#how">How it works</a></header>
)

export const Footer = () => (
  <>
    <Weave />
    <footer className="dark"><div className="wrap"><Logo height={50} /><p>Grew out of SmartBasket AI, built by Team Dark Horse for the AGENTRIX '26 hackathon. Prices shown are demo data.</p></div></footer>
  </>
)
