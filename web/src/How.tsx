import type { Plan } from './api'
import { Footer, Nav } from './Website'
import { Weave } from './parts'

const STEPS = [
  ['You type or tap', 'It reads your message, even with spelling mistakes or Singlish, and finds the people, days and budget.', 'Supervisor'],
  ['It asks, never guesses', 'If something important is missing, it asks you for it and waits.', 'Supervisor'],
  ['It picks meals', 'It suggests dinners using only food that your shops sell.', 'Meal Planner, Gemini'],
  ['It adds up shop prices', 'Every price comes from the database. The AI is never allowed to make one up.', 'Ingredient Parser, Basket Optimizer'],
  ['It checks the budget', 'Too expensive? It finds cheaper swaps and goes back to picking meals, up to 3 tries.', 'Critic'],
  ['You can change it', 'It replaces only the dinners you mean. A food you refuse is blocked in code, not just in the AI’s instructions.', 'Plan Editor'],
]
const FACTS = [
  ['3 tries', 'to fit the budget. After that you get the cheapest plan it found, and it says so.'],
  ['A daily limit', 'on AI calls. After that the app plans with its own rules.'],
  ['Only yours', 'Each browser can open only its own plans.'],
]
const STACK = [
  ['Page', 'React and TypeScript'],
  ['Backend', 'Python and FastAPI'],
  ['Agent', 'LangGraph, with a budget check loop'],
  ['AI model', 'Gemini, with offline rules if it is down'],
]

export function How({ plan }: { plan: Plan | null }) {
  return (
    <>
      <div className="dark">
        <Nav />
        <div className="wrap intro">
          <h1>What happens after you press the button</h1>
          <p>The AI suggests. Plain code handles your money, your privacy and the final check.</p>
          <a className="main" href="#">Plan our week</a>
        </div>
      </div>
      <Weave />
      <main className="wrap how">
        <ol className="steps">{STEPS.map(([title, text, agent]) => <li key={title}><h2>{title}</h2><p>{text}</p><b>{agent}</b></li>)}</ol>
        <div className="facts">{FACTS.map(([big, text]) => <div key={big}><strong>{big}</strong><p>{text}</p></div>)}</div>
        {plan && (
          <section className="trace">
            <h2>What the agents did for your last plan</h2>
            <ol>{plan.trace.map((step, i) => <li key={i}><b>{step.agent}</b><span>{step.summary}</span><i>{step.ai_used ? 'Gemini' : 'Code'}, {step.duration_ms} ms</i></li>)}</ol>
          </section>
        )}
      </main>
      <section className="dark">
        <div className="wrap devs">
          <div><h2>For developers</h2><p>The code and the tests are public.</p><a className="main" href="https://github.com/Cognix-0/Smart-Basket-Multi-Agent-System">See the code</a></div>
          <dl>{STACK.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
        </div>
      </section>
      <Footer />
    </>
  )
}
