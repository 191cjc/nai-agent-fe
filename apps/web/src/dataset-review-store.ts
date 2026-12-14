import { makeAutoObservable } from 'mobx'

/**
 * Open state of the 「修改请求」 page. Request lists, item pages and previews belong to the
 * lazily loaded page itself and are discarded when it closes, on logout and on reset.
 */
export class DatasetReviewStore {
  open = false
  /** Experiments whose discard/mirror marks changed while the page was open. */
  changedExperiments = new Set<string>()

  constructor(
    private readonly onClose: (changedExperiments: ReadonlySet<string>) => void = () => {},
    private readonly onShow: () => void = () => {},
  ) {
    makeAutoObservable(this, undefined, { autoBind: true })
  }

  show(): void {
    this.open = true
    this.onShow()
  }

  noteChanged(experimentIds: Iterable<string>): void {
    for (const id of experimentIds) this.changedExperiments.add(id)
  }

  close(): void {
    if (!this.open) return
    this.open = false
    const changed = this.changedExperiments
    this.changedExperiments = new Set()
    if (changed.size) this.onClose(changed)
  }

  reset(): void {
    this.open = false
    this.changedExperiments = new Set()
  }
}
