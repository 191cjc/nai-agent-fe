import { makeAutoObservable } from 'mobx'
import type { ComfyTab } from './comfy-store'

export type WorkspaceSection = 'studio' | 'scene' | 'datasets' | 'gallery' | 'assets'
export type DatasetSubTab = 'workflow' | 'style-batch' | 'review-requests' | 'saved'
export type GallerySubTab = 'novelai' | 'comfy'
export type AssetsSubTab = 'loras' | 'characters' | 'recipes' | 'glossary' | 'training-archive'

export interface RouteTarget {
  section: WorkspaceSection
  datasetTab?: DatasetSubTab
  galleryTab?: GallerySubTab
  assetsTab?: AssetsSubTab
  openGpu?: boolean
}

export const WORKSPACE_SECTIONS: readonly { id: WorkspaceSection; label: string }[] = [
  { id: 'studio', label: '出图' },
  { id: 'scene', label: '场景重绘' },
  { id: 'datasets', label: '训练集与角色' },
  { id: 'gallery', label: '图库' },
  { id: 'assets', label: '资产库' },
]

export const DATASET_SUBTABS: readonly { id: DatasetSubTab; label: string }[] = [
  { id: 'workflow', label: '角色工作流' },
  { id: 'style-batch', label: '画风批跑' },
  { id: 'review-requests', label: '修改请求' },
  { id: 'saved', label: '已保存与合集' },
]

export const GALLERY_SUBTABS: readonly { id: GallerySubTab; label: string }[] = [
  { id: 'novelai', label: 'NovelAI 记录' },
  { id: 'comfy', label: 'ComfyUI 图库' },
]

export const ASSETS_SUBTABS: readonly { id: AssetsSubTab; label: string }[] = [
  { id: 'loras', label: 'LoRA 库' },
  { id: 'characters', label: '角色预设' },
  { id: 'recipes', label: '随机配方' },
  { id: 'glossary', label: '翻译词典' },
  { id: 'training-archive', label: '训练归档' },
]

/** Map legacy ComfyStore tab names into top-level workspace routes. */
export function routeForComfyTab(tab: ComfyTab): RouteTarget {
  switch (tab) {
    case 'scene': return { section: 'scene' }
    case 'gallery': return { section: 'gallery', galleryTab: 'comfy' }
    case 'loras': return { section: 'assets', assetsTab: 'loras' }
    case 'training': return { section: 'assets', assetsTab: 'training-archive' }
    case 'servers':
    case 'profiles':
      return { section: 'scene', openGpu: true }
  }
}

/** Which ComfyStore tab backs a given top-level route, if any. */
export function comfyTabForRoute(
  section: WorkspaceSection,
  galleryTab: GallerySubTab,
  assetsTab: AssetsSubTab,
): ComfyTab | null {
  if (section === 'scene') return 'scene'
  if (section === 'gallery' && galleryTab === 'comfy') return 'gallery'
  if (section === 'assets') {
    if (assetsTab === 'recipes' || assetsTab === 'glossary') return null
    if (assetsTab === 'loras') return 'loras'
    if (assetsTab === 'training-archive') return 'training'
    return 'loras'
  }
  return null
}

/** Owns the active top-level workspace section, sub-tabs, and global header popovers. */
export class WorkspaceNavStore {
  section: WorkspaceSection = 'studio'
  datasetTab: DatasetSubTab = 'workflow'
  galleryTab: GallerySubTab = 'novelai'
  assetsTab: AssetsSubTab = 'loras'
  tasksOpen = false
  gpuOpen = false

  constructor() {
    makeAutoObservable(this, undefined, { autoBind: true })
  }

  get comfyTab(): ComfyTab | null {
    return comfyTabForRoute(this.section, this.galleryTab, this.assetsTab)
  }

  go(target: RouteTarget): void {
    this.section = target.section
    if (target.datasetTab) this.datasetTab = target.datasetTab
    if (target.galleryTab) this.galleryTab = target.galleryTab
    if (target.assetsTab) this.assetsTab = target.assetsTab
    this.tasksOpen = false
    this.gpuOpen = Boolean(target.openGpu)
  }

  setDatasetTab(tab: DatasetSubTab): void {
    this.section = 'datasets'
    this.datasetTab = tab
  }

  setGalleryTab(tab: GallerySubTab): void {
    this.section = 'gallery'
    this.galleryTab = tab
  }

  setAssetsTab(tab: AssetsSubTab): void {
    this.section = 'assets'
    this.assetsTab = tab
  }

  toggleTasks(): void {
    const next = !this.tasksOpen
    this.tasksOpen = next
    if (next) this.gpuOpen = false
  }

  closeTasks(): void {
    this.tasksOpen = false
  }

  toggleGpu(): void {
    const next = !this.gpuOpen
    this.gpuOpen = next
    if (next) this.tasksOpen = false
  }

  openGpu(): void {
    this.gpuOpen = true
    this.tasksOpen = false
  }

  closeGpu(): void {
    this.gpuOpen = false
  }

  closePopovers(): void {
    this.tasksOpen = false
    this.gpuOpen = false
  }

  reset(): void {
    this.section = 'studio'
    this.datasetTab = 'workflow'
    this.galleryTab = 'novelai'
    this.assetsTab = 'loras'
    this.tasksOpen = false
    this.gpuOpen = false
  }
}
