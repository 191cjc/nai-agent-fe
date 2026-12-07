import { lazy } from 'react'

// The prompt library and zip writer load only when a dataset panel opens.
export const DatasetRunConfig = lazy(() => import('./DatasetRun').then(module => ({ default: module.DatasetRunConfig })))
export const CharacterWorkflow = lazy(() => import('./CharacterWorkflow').then(module => ({ default: module.CharacterWorkflow })))
export const DatasetExportPanel = lazy(() => import('./DatasetRun').then(module => ({ default: module.DatasetExportPanel })))
export const DatasetItemGloss = lazy(() => import('./PromptGloss').then(module => ({ default: module.DatasetItemGloss })))
export const CaptionEditor = lazy(() => import('./CaptionEditor').then(module => ({ default: module.CaptionEditor })))
export const ReviewGrid = lazy(() => import('./ReviewGrid').then(module => ({ default: module.ReviewGrid })))
export const ComfyWorkspace = lazy(() => import('./ComfyWorkspace').then(module => ({ default: module.ComfyWorkspace })))
export const DatasetReviewRequests = lazy(() => import('./DatasetReviewRequests').then(module => ({ default: module.DatasetReviewRequests })))
