import type { GenerationView } from './api'

/** Original image identities stay stable even when some slots have been purged. */
export function imagePurged(job: GenerationView, index: number): boolean {
  return job.purged_images?.includes(index) === true || job.purge_pending_images?.includes(index) === true
}

/** Cached image bytes stay original; presentation and exports share this edit state. */
export function imageMirrored(job: GenerationView, index: number): boolean {
  return !imagePurged(job, index) && job.mirrored_images?.includes(index) === true
}

export function withImageMirror(job: GenerationView, index: number, mirrored: boolean): GenerationView {
  if (imagePurged(job, index)) return job
  const marks = new Set(job.mirrored_images ?? [])
  if (mirrored) marks.add(index)
  else marks.delete(index)
  return { ...job, mirrored_images: [...marks].sort((left, right) => left - right) }
}

export interface ImageMirrorUpdate {
  jobId: string
  index: number
  mirrored: boolean
  revision: number
}

/** Reapply writes accepted after a metadata read started, without masking later reads. */
export function applyImageMirrorUpdates(job: GenerationView, updates: Iterable<ImageMirrorUpdate>, since: number): GenerationView {
  let updated = job
  for (const change of updates) {
    if (change.jobId === job.id && change.revision > since) updated = withImageMirror(updated, change.index, change.mirrored)
  }
  return updated
}

export function retainedImageIndexes(job: GenerationView): number[] {
  return job.status === 'succeeded' ? job.image_urls.flatMap((_path, index) => imagePurged(job, index) ? [] : [index]) : []
}

export function allImagesPurged(job: GenerationView): boolean {
  return job.status === 'succeeded' && job.image_count > 0
    && Array.from({ length: job.image_count }, (_value, index) => index).every(index => imagePurged(job, index))
}
