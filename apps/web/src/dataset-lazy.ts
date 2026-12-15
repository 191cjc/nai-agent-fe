import { lazy } from 'react'

// Lazy-loaded workspaces and heavy panels.
export const DatasetRunConfig = lazy(() => import('./DatasetRun').then(module => ({ default: module.DatasetRunConfig })))
export const CharacterWorkflow = lazy(() => import('./CharacterWorkflow').then(module => ({ default: module.CharacterWorkflow })))
export const DatasetExportPanel = lazy(() => import('./DatasetRun').then(module => ({ default: module.DatasetExportPanel })))
export const DatasetItemGloss = lazy(() => import('./PromptGloss').then(module => ({ default: module.DatasetItemGloss })))
export const CaptionEditor = lazy(() => import('./CaptionEditor').then(module => ({ default: module.CaptionEditor })))
export const ReviewGrid = lazy(() => import('./ReviewGrid').then(module => ({ default: module.ReviewGrid })))
export const DatasetReviewRequests = lazy(() => import('./DatasetReviewRequests').then(module => ({ default: module.DatasetReviewRequests })))
export const ComfyScenePage = lazy(() => import('./ComfyWorkspace').then(module => ({ default: module.ComfyScenePage })))
export const ComfyGalleryView = lazy(() => import('./ComfyWorkspace').then(module => ({ default: module.ComfyGalleryView })))
export const ComfyLorasView = lazy(() => import('./ComfyWorkspace').then(module => ({ default: module.ComfyLorasView })))
export const ComfyCharactersView = lazy(() => import('./ComfyWorkspace').then(module => ({ default: module.ComfyCharactersView })))
export const ComfyTrainingArchiveView = lazy(() => import('./ComfyWorkspace').then(module => ({ default: module.ComfyTrainingArchiveView })))

export const RecipeManagerPage = lazy(() => import('./RecipeEditor').then(module => ({ default: module.RecipeManagerPage })))
export const LazyRecipeEditor = lazy(() => import('./RecipeEditor').then(module => ({ default: module.RecipeEditor })))
export const GlossaryPage = lazy(() => import('./GlossaryPage').then(module => ({ default: module.GlossaryPage })))
