# Frontend Hook Guidelines

## Rules of Hooks & Effects

- Strictly satisfy `eslint-plugin-react-hooks` (`rules-of-hooks` and
  `exhaustive-deps`).
- Use `useEffect` only to synchronize with external browser systems (event
  listeners, `ResizeObserver`, `AbortController`, object-URL revocation,
  WebGL/Three.js lifecycle, and `requestAnimationFrame`), never to mirror MobX
  observable state into duplicate React `useState`.
- Always return a cleanup function that aborts in-flight requests, clears
  timers, detaches listeners, disposes Three.js resources, and revokes any
  temporary `URL.createObjectURL` handles owned by the component.
- Guard async completions against stale sessions, closed popovers, or unmounted
  components (cancel via `AbortController` or a monotonic request/session token
  held in the store).
- Keep shared viewport helpers (such as `useIsMobile` in `mobile.ts`) focused
  and side-effect-free on unmount.
