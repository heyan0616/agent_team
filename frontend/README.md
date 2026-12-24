# Nexus — Virtual Team OS · Frontend

Phase 1 mission-control SPA for the Nexus backend. Built with **React 18 + TypeScript + Vite**, hand-written CSS and `lucide-react` icons. No UI framework, no `dangerouslySetInnerHTML`.

## Run

```bash
cd frontend
npm install
npm run dev        # http://127.0.0.1:5173  (Vite proxies /api → http://127.0.0.1:8000)
```

The dev server proxies both HTTP `/api` and WebSocket `/api/v1/ws/...` to the FastAPI backend. Start the backend separately at `127.0.0.1:8000` (if it runs elsewhere, change the proxy `target` in `vite.config.ts`):

```bash
npm run dev
```

Other scripts:

```bash
npm run build      # tsc -b && vite build → dist/
npm run preview    # serve dist/ on 127.0.0.1:4173
npm run typecheck  # types only
```

## Routes

| Path | Page |
| --- | --- |
| `/` | Mission Control dashboard — hero, KPIs, quick-start run launcher, recent runs, active team, system/provider badges, template shortcuts |
| `/agents`, `/agents/new`, `/agents/:id` | Agent roster (search/category/enabled filters), create/edit form, detail view with test-run/duplicate/delete, run history, version/timestamps |
| `/workflows`, `/workflows/new`, `/workflows/:id` | Workflow list and editor: visual DAG canvas, node/edge form editor, raw JSON editor, validate, test-run, duplicate/delete |
| `/hives`, `/hives/new`, `/hives/:id` | AI Team (HIVE) list and editor: topology picker, coordinator, members with responsibilities, collaboration, budget, required outputs, validate/test-run |
| `/runs`, `/runs/:id` | Runs list (status/search filters) and the Run showpiece: overview, safe Markdown result, artifacts, approvals, input requests, steps, HIVE Mission Room, raw events; live WebSocket + REST snapshot fallback |
| `/conversations` | Conversation list + chat UI (consultant, agent, team). Consultant replies may carry a Team Blueprint that can be **edited** (title, agents, responsibilities, skills, tools, mode) before applying as HIVE or WORKFLOW |
| `/consultant` | Consultant / Team Blueprint builder: prompt → blueprint → inspect/edit → apply |
| `/schedules` | Schedules list, create/edit modal (target type/id, date/interval/cron trigger, payload, policies, timezone, enabled), enable toggle, run-now, delete |
| `/templates` | Template catalog with kind/category filters, detail inspect, and “Use template” via existing create endpoints when the template shape maps cleanly |
| `/library` | Tools & Skills: tools with permission badges and test UI (handles `202` approval-required), skills list/create/edit |
| `/settings` | Effective system config with sources, provider/storage/scheduler status, safe editable runtime/UI fields via `PUT /system/config` |

Unknown paths render a styled 404.

## Structure

```
src/
  main.tsx, App.tsx            app entry + routes (lazy-loaded pages)
  api/client.ts, api/types.ts  typed fetch/WS helpers, error normalization
  state/AppState.tsx           theme, toasts, system status context
  hooks/                       useApi, useAsync, useRunStream (WS + polling)
  components/                  AppShell, CommandPalette, ui primitives, RunLauncher,
                               BlueprintCard/Panel, HiveMissionRoom, RunRow,
                               TestRunDialog, DeleteDialog, ValidationPanel, markdown
  pages/                       one file per route area
  styles/                      tokens, base, components, shell, page families
```

## Behaviour notes

- **Theme**: dark-first “mission control” palette; light theme supported. Theme choice and sidebar collapse persist in `localStorage`. Motion respects `prefers-reduced-motion` and the backend `ui.reduce_motion` flag.
- **Run detail**: connects to `/api/v1/ws/runs/{id}?last_sequence=N` (ws/wss derived from `location`), reconnects with backoff, and polls `GET /runs/{id}` every ~1.5 s while the run is active as a fallback/snapshot source. Events are merged by `sequence`; a disconnected or unsupported WebSocket degrades gracefully to polling. Demo/simulation runs are labelled “Simulation / Demo” using run fields.
- **Artifacts**: metadata via the run snapshot; content fetched with `fetch` → `Blob` (download/open) or linked to `/api/v1/artifacts/{id}/content`. No backend fields are invented.
- **Markdown**: result text is rendered by a small tokenising renderer into React elements (no raw HTML injection).
- **Consultant blueprint apply**: sends `{ blueprint, mode }` plus mode via the documented `POST /consultant/blueprints/apply` with the full TeamBlueprint object; the editable copy from the chat/blueprint card is what gets applied. Blueprint edits stay client-side until applied.
- **Templates**: there is no documented apply endpoint, so “Use template” is only offered when the template payload maps onto an existing create endpoint (e.g. HIVE / workflow draft). Otherwise the page opens the read-only inspect view; no fake backend calls.
- **Schedules** are in-process jobs; the UI words this explicitly and links to target entities.
- **Backend contract**: base `/api/v1`; collections `{items,total}`; errors `{error:{code,message,details}}`. All request/response fields come from `backend/app/domain/models.py` at the time this frontend was built, cross-checked with `docs/API.md`. If the backend changes, update `src/api/types.ts`.
- **No auth layer** is implemented — the backend is expected to be reachable on localhost.

## Build status

`npm run build` (strict `tsc -b` + Vite production build) passes. `npm install` completed from the local npm cache. The `dist/` output is the latest build.

## Known limitations

- Visual DAG preview is read-only: nodes/edges are edited through the structured form or JSON editor, not by dragging on the canvas.
- WebSocket is best-effort; snapshot polling is the source of truth and the UI remains functional if WS is blocked.
- Template “Use” coverage depends on the template payload matching documented create shapes; unsupported template kinds remain inspect-only.
- `ui.theme` / `ui.reduce_motion` saved to the backend are defaults; the browser's locally remembered theme takes precedence for this device.
- Phase 1 frontend only: no end-user auth, no offline mode, no multi-tenant switching. Backend must be running for live data (pages show error blocks with retry when it is not).
