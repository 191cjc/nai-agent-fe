import { observer } from 'mobx-react-lite'
import { BookUser, ChevronRight, FlaskConical, GraduationCap, History, ListChecks, LogOut, Package, Server, Settings2, Sparkles, Tags } from 'lucide-react'
import type { AppStore } from './store'
import type { ComfyTab } from './comfy-store'

type Panel = 'settings' | 'history' | 'tags' | 'advice'

/** Phone 「更多」 page: every feature that has no bottom tab of its own. */
export const MorePage = observer(({ store, onPanel, onHistoryMode }: {
  store: AppStore; onPanel: (panel: Panel) => void; onHistoryMode: (mode: 'generations' | 'experiments') => void
}) => {
  const comfy = (tab: ComfyTab) => { void store.comfy.show(tab) }
  const item = (label: string, Icon: typeof Tags, onClick: () => void, hint?: string) =>
    <button type="button" className="more-item" onClick={onClick}><Icon size={18} aria-hidden="true" /><span>{label}{hint && <small>{hint}</small>}</span><ChevronRight size={16} aria-hidden="true" /></button>
  return <div className="mobile-page more-page">
    <div className="mobile-page-head"><h2>更多</h2><span className="subtle">{store.auth.user?.label}</span></div>
    <h3>出图</h3>
    {item('生成设置', Settings2, () => onPanel('settings'), '模型、尺寸、采样、种子')}
    {item('提示词查询', Tags, () => onPanel('tags'))}
    {item('AI 建议', Sparkles, () => onPanel('advice'))}
    {item('实验与训练集记录', FlaskConical, () => { onHistoryMode('experiments'); onPanel('history') })}
    <h3>角色与训练</h3>
    {item('角色预设', BookUser, () => comfy('scene'), '在重绘页「角色预设」管理')}
    {item('角色 LoRA 工作流', History, () => { void store.characterWorkflows.show() })}
    {item('训练集修改请求', ListChecks, store.datasetReview.show, '审核打分程序的弃置、训练词、镜像建议')}
    {item('LoRA 训练', GraduationCap, () => comfy('training'))}
    <h3>ComfyUI</h3>
    {item('GPU 服务器', Server, () => comfy('servers'))}
    {item('LoRA 库', Package, () => comfy('loras'))}
    {item('环境配置', Settings2, () => comfy('profiles'))}
    <button type="button" className="more-item danger" disabled={store.auth.loggingOut} onClick={() => void store.auth.logout()}>
      <LogOut size={18} aria-hidden="true" /><span>退出登录</span></button>
  </div>
})
