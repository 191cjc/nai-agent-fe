import { observer } from 'mobx-react-lite'
import { Images, ListChecks, Menu, PenTool, WandSparkles } from 'lucide-react'
import type { AppStore } from './store'
import { mobileUi, setMobileTab, type MobileTab } from './mobile'

const ITEMS: [MobileTab, string, typeof Images][] = [
  ['create', '出图', WandSparkles], ['results', '结果', Images], ['repaint', '重绘', PenTool], ['tasks', '任务', ListChecks], ['more', '更多', Menu],
]

/** Running work across NovelAI, ComfyUI runs, full-auto chains and LoRA trainings. */
export function activeTaskCount(store: AppStore): number {
  const comfy = store.comfy
  return (store.generation.activeId ? 1 : 0) + comfy.activeRuns.length + comfy.activeTrainings.length
    + comfy.scene.autos.filter(chain => chain.status === 'generating' || chain.status === 'repainting').length
}

/** Which tab is showing, including the ComfyUI page opened from elsewhere. */
export function currentMobileTab(store: AppStore): MobileTab {
  if (store.comfy.open) return store.comfy.tab === 'scene' ? 'repaint' : store.comfy.tab === 'gallery' ? 'results' : 'more'
  return mobileUi.tab === 'repaint' ? 'create' : mobileUi.tab
}

export function goMobile(store: AppStore, tab: MobileTab): void {
  if (tab === 'repaint') {
    setMobileTab('repaint')
    void store.comfy.show('scene')
    return
  }
  if (store.comfy.open) store.comfy.close()
  if (store.characterWorkflows.open) store.characterWorkflows.close()
  setMobileTab(tab)
}

export const MobileNav = observer(({ store }: { store: AppStore }) => {
  const current = currentMobileTab(store)
  const busy = activeTaskCount(store)
  return <nav className="mobile-nav" aria-label="主导航">
    {ITEMS.map(([tab, label, Icon]) => <button key={tab} type="button" className={current === tab ? 'active' : ''}
      aria-current={current === tab ? 'page' : undefined} onClick={() => goMobile(store, tab)}>
      <Icon size={21} aria-hidden="true" /><span>{label}</span>
      {tab === 'tasks' && busy > 0 && <b className="mobile-badge" aria-label={`${busy} 个进行中`}>{busy}</b>}
    </button>)}
  </nav>
})
