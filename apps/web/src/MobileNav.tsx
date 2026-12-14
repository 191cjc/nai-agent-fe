import { observer } from 'mobx-react-lite'
import { Images, ListChecks, Menu, PenTool, WandSparkles } from 'lucide-react'
import type { AppStore } from './store'
import { mobileUi, setMobileTab, type MobileTab } from './mobile'
import { activeTaskCount } from './TasksPage'

const ITEMS: [MobileTab, string, typeof Images][] = [
  ['create', '出图', WandSparkles],
  ['repaint', '重绘', PenTool],
  ['results', '图库', Images],
  ['tasks', '任务', ListChecks],
  ['more', '更多', Menu],
]

export { activeTaskCount }

export function currentMobileTab(store: AppStore): MobileTab {
  if (mobileUi.tab === 'tasks' || mobileUi.tab === 'more') return mobileUi.tab
  switch (store.nav.section) {
    case 'studio': return 'create'
    case 'scene': return 'repaint'
    case 'gallery': return 'results'
    case 'datasets':
    case 'assets':
      return 'more'
  }
}

export function goMobile(store: AppStore, tab: MobileTab): void {
  store.savedResults.close()
  if (tab === 'create') {
    setMobileTab('create')
    store.navigate({ section: 'studio' })
    return
  }
  if (tab === 'repaint') {
    setMobileTab('repaint')
    store.navigate({ section: 'scene' })
    return
  }
  if (tab === 'results') {
    setMobileTab('results')
    store.navigate({ section: 'gallery' })
    return
  }
  setMobileTab(tab)
  store.nav.closePopovers()
}

export const MobileNav = observer(({ store }: { store: AppStore }) => {
  const current = currentMobileTab(store)
  const busy = activeTaskCount(store)
  return <nav className="mobile-nav" aria-label="主导航">
    {ITEMS.map(([tab, label, Icon]) => <button key={tab} type="button" className={current === tab ? 'active' : ''}
      aria-current={current === tab ? 'page' : undefined} onClick={() => goMobile(store, tab)}>
      <Icon size={20} aria-hidden="true" /><span>{label}</span>
      {tab === 'tasks' && busy > 0 && <b className="mobile-badge" aria-label={`${busy} 个进行中`}>{busy}</b>}
    </button>)}
  </nav>
})
