import { StrictMode, useEffect, useSyncExternalStore } from 'react'
import { createRoot } from 'react-dom/client'
import { How } from './How'
import { Phone } from './Phone'
import { Website } from './Website'
import './styles.css'
import { usePlanner } from './usePlanner'

const wideScreen = matchMedia('(min-width: 900px)')
const onWidth = (tell: () => void) => {
  wideScreen.addEventListener('change', tell)
  return () => wideScreen.removeEventListener('change', tell)
}
const onHash = (tell: () => void) => {
  addEventListener('hashchange', tell)
  return () => removeEventListener('hashchange', tell)
}

function App() {
  const app = usePlanner()
  const wide = useSyncExternalStore(onWidth, () => wideScreen.matches)
  const hash = useSyncExternalStore(onHash, () => location.hash)
  useEffect(() => {
    scrollTo(0, 0)
  }, [hash])
  if (hash === '#how') return <How plan={app.plan} />
  return wide ? <Website app={app} /> : <Phone app={app} />
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
