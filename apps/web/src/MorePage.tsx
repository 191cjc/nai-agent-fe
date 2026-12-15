import { useEffect, useState } from 'react'
import { observer } from 'mobx-react-lite'
import {
  Archive, BookUser, ChevronRight, Cpu, FolderKanban, Languages, Layers,
  ListChecks, LogOut, Package, Settings2, Sparkles, Tags, UserRound,
} from 'lucide-react'
import type { AppStore } from './store'
import { setMobileTab } from './mobile'

type StudioPanel = 'settings' | 'tags' | 'advice'

/** Phone 「更多」 hub: opens Studio drawers, Datasets & Workflows, Assets, or Colab GPU control. */
export const MorePage = observer(({ store, onStudioPanel }: {
  store: AppStore; onStudioPanel: (panel: StudioPanel) => void
}) => {
  const [confirmLogout, setConfirmLogout] = useState(false)
  useEffect(() => {
    if (!confirmLogout) return
    const timer = window.setTimeout(() => setConfirmLogout(false), 5000)
    return () => window.clearTimeout(timer)
  }, [confirmLogout])
  const goRoute = (target: Parameters<AppStore['navigate']>[0]) => {
    setMobileTab('create')
    store.navigate(target)
  }
  const openDrawer = (panel: StudioPanel) => {
    setMobileTab('create')
    store.navigate({ section: 'studio' })
    onStudioPanel(panel)
  }
  const item = (label: string, Icon: typeof Tags, onClick: () => void, hint?: string) => (
    <button type="button" className="more-item" onClick={onClick}>
      <Icon size={18} aria-hidden="true" />
      <span>{label}{hint && <small>{hint}</small>}</span>
      <ChevronRight size={16} aria-hidden="true" />
    </button>
  )
  return <div className="mobile-page more-page">
    <div className="mobile-page-head"><h2>更多</h2></div>

    <h3>出图工具</h3>
    {item('生成设置', Settings2, () => openDrawer('settings'), '模型、尺寸、采样、种子')}
    {item('提示词查询', Tags, () => openDrawer('tags'))}
    {item('AI 建议', Sparkles, () => openDrawer('advice'))}

    <h3>训练集与角色</h3>
    {item('角色工作流', UserRound, () => goRoute({ section: 'datasets', datasetTab: 'workflow' }), '角色视图 → 特征 → 训练集')}
    {item('画风批跑', Layers, () => goRoute({ section: 'datasets', datasetTab: 'style-batch' }), '固定画风 + 随机配方批量出图')}
    {item('修改请求', ListChecks, () => goRoute({ section: 'datasets', datasetTab: 'review-requests' }), '审核打分程序的弃置、训练词、镜像建议')}
    {item('已保存与合集', FolderKanban, () => goRoute({ section: 'datasets', datasetTab: 'saved' }), '浏览、审图、合集与导出 zip')}

    <h3>资产与算力</h3>
    {item('Colab GPU 控制', Cpu, () => { void store.comfy.ensureOpen(); store.nav.openGpu() }, '申请 / 复用 / 挂载 Drive / 连接 Anima')}
    {item('LoRA 库', Package, () => goRoute({ section: 'assets', assetsTab: 'loras' }), '上传、管理、组合切片')}
    {item('角色预设', BookUser, () => goRoute({ section: 'assets', assetsTab: 'characters' }), '绑定 Anima LoRA 与外观特征词')}
    {item('翻译词典', Languages, () => goRoute({ section: 'assets', assetsTab: 'glossary' }), '共享自定义中英词条与导入导出')}
    {item('训练归档', Archive, () => goRoute({ section: 'assets', assetsTab: 'training-archive' }), '历史训练记录与留存核验')}

    {confirmLogout
      ? <div className="more-logout-confirm" role="group" aria-label="确认退出登录">
          <button type="button" className="secondary danger" disabled={store.auth.loggingOut}
            onClick={() => { setConfirmLogout(false); void store.auth.logout() }}>确认退出登录</button>
          <button type="button" className="secondary" onClick={() => setConfirmLogout(false)}>取消</button>
        </div>
      : <button type="button" className="more-item danger" disabled={store.auth.loggingOut} onClick={() => setConfirmLogout(true)}>
          <LogOut size={18} aria-hidden="true" /><span>退出登录</span>
        </button>}
  </div>
})
