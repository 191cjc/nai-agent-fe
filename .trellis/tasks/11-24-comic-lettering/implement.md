# Implement
1. `lettering.ts` model, normalise, storage helpers, layout, geometry, render.
2. `lettering.test.ts`.
3. `LetteringEditor.tsx` + CSS in `styles.css`.
4. Wire into `ComfyWorkspace.tsx` ImageViewer.
5. Validate: `cd apps/web && npm run lint && npm test && npm run build`.
6. Spec: add a lettering section to frontend spec (new
   `.trellis/spec/frontend/comic-lettering-contract.md`, link from index).
Rollback: revert the commit; no data migration.
