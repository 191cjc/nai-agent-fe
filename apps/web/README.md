# Web workspace

Use Node 20+ and run `npm install` in `apps/web`. Start the API on
`127.0.0.1:8000` with `NAI_PUBLIC_ORIGIN=https://localhost:5173`, then run
`npm run dev` here and open `https://localhost:5173`. Vite serves HTTPS with
a local development certificate and proxies same-origin `/api/*` to the API.
Trust the development certificate in your browser when prompted; plain HTTP
cannot carry the API's Secure session cookie. The API's origin check must match
the browser URL exactly, including the port. Vite holds port 5173 by default
so it cannot silently select an origin that does not match the API setting.

Generated images are stored privately on the server for seven days; history
preserves parameters and experiment groups. Refresh/restart can reopen retained
images for comparison without resubmitting paid generation.
The positive editor separates style, shared scene text and up to six native
character descriptions. The negative editor opens in the same content area
from its compact side tab. Tag insertion has an explicit positive destination;
history reuse restores the separate sections and characters, while older flat
prompts populate shared text. Native characters require a compatible API and
V4/V4.5/V5 model; deploy the API before this frontend. See
`../../.trellis/spec/backend/native-character-contract.md` for the exact
supported-model subset and draggable normalized character coordinates.

Production builds can set `NAI_WEB_BASE_PATH=/novelai/`. The browser then calls
`/novelai/api/*`; the reverse proxy strips `/novelai` before forwarding to the
backend's `/api/*` routes. `NAI_PUBLIC_ORIGIN` remains the HTTPS origin only.

Style experiments run on the server after one explicit Start. Failed groups
are recorded and skipped; only explicit Stop prevents later groups. Closing
or refreshing the page and logging out detach the UI without stopping the run.
Login/reentry reconnects to the same active run; progress shows successes,
failures and the fixed effective seed. Historical comparisons load one image
at a time and never resubmit generation. No automatic retry of a failed group.

Training-set runs (训练集批跑) apply the current style section to a selected
set of built-in, content-only prompts as one durable server run. Each item is
one **paid** generation with seed base + N − 1; Stop, failure continuation and
reattachment work as for style experiments, and only one run of either kind
may be active. Saved dataset runs and selected history images can be exported
as a zip of clean PNGs plus content-only captions (optional trigger word),
read from retained images only within the seven-day retention window. See
`../../.trellis/spec/backend/dataset-run-contract.md`.

Character training sets (角色训练集) use the same durable dataset runs with
owner-private reference images (upload or 「设为参考图」 from the history viewer),
fixed character trait tags, vibe transfer (V4/V4.5 only) or image-to-image,
and an optional rotated style pool. Captions contain only content tags: no
style and no trait tags. 「根据参考图建议角色特征」 sends the selected reference
images to the configured AI advice provider on explicit request (paid). See
`../../.trellis/spec/backend/character-dataset-contract.md`.

「角色 LoRA 工作流」 opens the saved three-stage character dataset dialog.
Create a named workflow, choose original references, then explicitly generate
three independent GPT front/side/back images preserving the source design and
art style. Each view supports text corrections and a retained version history;
choose a confirmed version manually. Next request bilingual identity advice
or edit traits yourself, then explicitly apply/review them against the selected
trio. The final stage has independent editable GPT and NovelAI Precise content
libraries and four-style default pools. One action accepts both dataset runs
atomically; queue waits and Stop remain independent per branch. Use the existing
result viewer for review and export.

Names, references, revisions, advice, edited traits, both configurations and
launch links are saved privately on the server. Closing/reopening restores the
workflow without submitting paid requests. New revisions and advice never
silently replace confirmed choices; interrupted uncertain work requires an
explicit retry. Saved workflows protect their source and preparation images
from generic deletion. This feature prepares datasets; it does not run GPU
LoRA training. Deploy the schema16-compatible API before this frontend. See
`../../.trellis/spec/backend/character-workflow-contract.md`.

For new style and character LoRA training, prefix the trigger word with `aoqi`
by direct concatenation: `shipo` becomes `aoqishipo`, and `ciyuan` becomes
`aoqiciyuan`. Do not insert a space, underscore or hyphen between `aoqi` and
the original trigger. Use the complete trigger in both exported training
captions and prompts that use the trained LoRA.
