import { useEffect, useState } from 'react'
import { observable, runInAction } from 'mobx'

/** Phone layout: bottom navigation instead of the side rail (see MobileNav). */
export const MOBILE_QUERY = '(max-width: 760px)'
export type MobileTab = 'create' | 'results' | 'repaint' | 'tasks' | 'more'
export const mobileUi = observable({ tab: 'create' as MobileTab })
export const setMobileTab = (tab: MobileTab) => runInAction(() => { mobileUi.tab = tab })

export function useIsMobile(): boolean {
  const [mobile, setMobile] = useState(() => typeof window !== 'undefined' && window.matchMedia(MOBILE_QUERY).matches)
  useEffect(() => {
    const query = window.matchMedia(MOBILE_QUERY)
    const update = () => setMobile(query.matches)
    update()
    query.addEventListener('change', update)
    return () => query.removeEventListener('change', update)
  }, [])
  return mobile
}
