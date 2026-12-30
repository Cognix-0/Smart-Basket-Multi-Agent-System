import bag from './bag.svg'
import { Back, Budget, Chips, Logo, Meals, SayBox, ShoppingList, Title, Weave, listSummary } from './parts'
import { QUESTIONS, count, family, rupees, type Planner } from './usePlanner'

export function Phone({ app }: { app: Planner }) {
  if (app.busy === 'making') return <Making />
  if (app.view === 'ask') return <Ask app={app} />
  if (app.view === 'plan' && app.plan) return <Week app={app} />
  if (app.view === 'list' && app.plan) return <List app={app} />
  return (
    <main className="screen dark start">
      <header><Logo height={50} /><a href="#how">How it works</a></header>
      <img className="bag" src={bag} alt="" />
      <h1>What does your family need this week?</h1>
      <p>Meals and a shopping list inside your budget.</p>
      <div className="foot">
        {app.note && <p role="alert">{app.note}</p>}
        <button type="button" className="main" onClick={() => { app.setStep(0); app.setView('ask') }}>Plan our week</button>
        <SayBox id="own" label="Or type it your way" showLabel placeholder="Dinner for 5, 4 days, Rs. 6,000" disabled={!!app.busy} onSay={app.makeFromMessage} />
      </div>
    </main>
  )
}

export function Making() {
  return (
    <main className="screen dark making">
      <img className="bag" src={bag} alt="" />
      <div role="status"><h1>Planning your dinners</h1><p>Choosing meals and checking shop prices. This can take a minute.</p></div>
    </main>
  )
}

function Ask({ app }: { app: Planner }) {
  const question = QUESTIONS[app.step]
  const value = app.answers[question.key]
  const { people, days } = app.answers
  const answered = [count(people, 'person', 'people'), count(days, 'day', 'days')].slice(0, app.step).join(', ')
  const back = () => (app.step ? app.setStep(app.step - 1) : app.setView('start'))
  return (
    <main className="screen ask">
      <header><Back label="Back" onClick={back} /><span>Question {app.step + 1} of 3</span></header>
      <Title key={question.key}>{question.ask}</Title>
      <p>{question.hint}</p>
      <div className="answer">
        <output className={question.key}>{question.key === 'budget' ? rupees(value) : value}</output>
        <div>
          <button type="button" aria-label="Less" onClick={() => app.answer(question.key, -question.by)}>−</button>
          <button type="button" aria-label="More" onClick={() => app.answer(question.key, question.by)}>+</button>
        </div>
      </div>
      <div className="foot">
        {app.note && <p role="alert">{app.note}</p>}
        {app.step > 0 && <button type="button" className="link" onClick={back}>{answered}. Change</button>}
        {app.step < 2
          ? <button type="button" className="main" onClick={() => app.setStep(app.step + 1)}>Next</button>
          : <button type="button" className="main" onClick={app.makeFromAnswers}>Make our plan</button>}
      </div>
      <Weave />
    </main>
  )
}

function Week({ app }: { app: Planner }) {
  const reply = app.talk.filter((line) => !line.mine).at(-1)?.text
  return (
    <main className="screen week">
      <div className="top dark">
        <Back label="Back to the questions" onClick={() => { app.setStep(2); app.setView('ask') }} />
        <Title>Your dinners are ready</Title>
        <Budget app={app} />
        <p>{family(app.plan!.answers)}</p>
      </div>
      <Weave />
      <Meals app={app} />
      <div className="foot">
        <p role="status">{app.busy ? 'Changing your plan…' : reply}</p>
        <Chips app={app} />
        <SayBox id="change" label="Tell us what to change" placeholder="Tell us what to change" disabled={!!app.busy} onSay={(message) => app.change({ message }, message)} />
        <button type="button" className="main" disabled={!!app.busy} onClick={() => app.setView('list')}>Make my shopping list</button>
      </div>
    </main>
  )
}

function List({ app }: { app: Planner }) {
  return (
    <main className="screen">
      <div className="top dark">
        <Back label="Back to your week" onClick={() => app.setView('plan')} />
        <Title>Shopping list</Title>
        <p role="status">{listSummary(app)}</p>
      </div>
      <Weave />
      <ShoppingList app={app} />
    </main>
  )
}
