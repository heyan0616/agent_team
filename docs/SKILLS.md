# Crewvane Skills 2.0 — Skill Studio and executable capabilities

A Crewvane Skill is a **portable capability package**, not just an instruction
blob. It carries a discovery description, a playbook, optional bundled files,
and an optional executable entrypoint. The same record can be as small as a
prompt or as large as a trusted backend handler — without changing the way
agents attach to it.

## What we compared

| Ecosystem | Package | Discovery and loading | Execution |
|---|---|---|---|
| [Agent Skills specification](https://agentskills.io/specification) | A folder with `SKILL.md` (`name`, `description` required in YAML frontmatter) plus optional `scripts/`, `references/`, `assets/`; optional `license`, `compatibility`, `metadata`, `allowed-tools` | Metadata is always cheap to load; the body and resources are loaded only when relevant. The guidance is to keep the main body short and move details into references | Scripts live with the skill; the host decides whether and how they run |
| [OpenAI tools — Skills](https://developers.openai.com/zh-Hans/api/docs/guides/tools-skills) | A versioned skill package rooted at `SKILL.md`, with supporting files | Progressive disclosure — first metadata, then instructions, then the files actually needed | Skills can ship runnable scripts; the host controls the execution environment |
| [Microsoft Agent Framework — Skills](https://learn.microsoft.com/en-us/agent-framework/agents/skills?pivots=programming-language-python) | File, code-defined, or MCP/remote skills; instructions and resources are separately addressable | Provider advertises skill metadata and can expose `load_skill`, `read_skill_resource`, and `run_skill_script` | Script support is opt-in with an explicit runner and sandbox; approvals / resource limits are a host responsibility |

The common design is **progressive disclosure**: discovery information is
small, instructions are loaded when activated, and files or executable logic
are only reached when needed. The host — not the skill author — owns the
execution boundary. Crewvane adopts that shape while keeping its existing
platform contracts: tool allowlists, Run gates, approvals, Step records and
audit.

## Data model

`SkillInput` (and its persisted `Skill`) contains:

- Identity and discovery — `name`, `description`, `version`, `category`,
  `tags`, `license`, `compatibility`, `metadata` (string map),
  `allowed_tools`, `enabled`.
- Playbook — `instructions`.
- Bundle — `files: [{path, content, encoding?}]`. `encoding` defaults to
  `utf-8`; use `base64` for binary assets (the decoded size is still capped
  at 256 KiB). Paths must be normalized relative paths under `scripts/`,
  `references/` or `assets/`; files may not escape the skill directory, use
  `..`, be absolute, or exceed 256 KiB each. Inline source is capped at
  64 KiB.
- Execution — `execution`:
  - `mode: "instructions"` — prompt-only (the default and the fully backward
    compatible case);
  - `mode: "inline"` — Python from `entrypoint` (a `.py` file under
    `scripts/`), arguments defined by an `input_schema`, `timeout_seconds`
    1–30;
  - `mode: "handler"` — bind a trusted server handler by `handler` id.
- Backward compatibility — `references`, `scripts` and
  `compatible_agent_types` remain readable; new files live in `files`, which
  is what the editor writes.

On disk a skill remains a directory:

```text
workspace/skills/<category>/<slug>/
  SKILL.md         # YAML frontmatter (discovery fields) + instructions body
  skill.yaml       # machine mirror, including execution settings
  scripts/run.py   # optional; an executable skill's entrypoint
  references/      # optional detail the model/editor can read
  assets/          # optional data or templates
```

The filesystem store writes the bundle atomically. Sidecar files that are
removed from the draft are removed from disk on update. PostgreSQL stores the
same definition payload as JSONB, so this shape needs no schema migration.
UTF-8 files are stored verbatim. A `base64` file is decoded to raw bytes when
written and re-encoded as base64 when loaded, so binary assets such as XLSX or
images never travel through the text editor as garbage text.

## Execution modes

### 1. Instructions (default)

The playbook is injected into the agent's system prompt next to the agent's
persona, capped per skill (2,200 characters) and overall (5,000 characters).
This is for methodology, checklists and writing conventions. No code runs.

### 2. Inline Python

For a short, deterministic transformation, the author writes Python in Skill
Studio's Files tab and chooses `scripts/run.py` as the entrypoint. The runtime:

- AST-checks the source before starting anything; imports are limited to a
  small pure-Python allowlist (e.g. `math`, `statistics`, `json`, `re`,
  `datetime`, `collections`) and dangerous builtins (`open`, `eval`, `exec`,
  `compile`, `input`, etc.) are absent;
- runs the file in a fresh `python -I` subprocess with a minimal environment,
  `resource` limits for memory and CPU, a wall timeout, and JSON-only stdin /
  stdout (the module must define `run(args)` and return a JSON-serializable
  value);
- validates `arguments` against the skill's JSON Schema and returns
  `{ok, mode, result, logs, duration_ms}` (failures add `error` and a
  machine-readable `code`).

This is a **bounded transformation sandbox**, not a general Python runtime:
there is no filesystem, network, subprocess or package installation access.
If the logic needs anything outside that boundary, it belongs in a handler.

### 3. Backend handler (trusted Python)

For complex work — database access, calls to an approved service, heavy
libraries — a developer registers a handler where code is reviewed and
deployed, then the skill author selects it in Skill Studio.

```python
@skill_handler(
    id="text.keyword_frequency",
    label="Text · keyword frequency",
    description="Count the most frequent terms in a passage.",
    input_schema={...},
    example={...},
)
def keyword_frequency(args: dict) -> dict: ...
```

Handlers ship built-in handlers `text.keyword_frequency`,
`text.markdown_outline`, and `data.csv_profile`. `GET /api/v1/skills/handlers`
returns the registry with schema and example. The UI never accepts arbitrary
handler source; adding a handler is a code change, a deliberate trust boundary.

## How an agent uses a skill

- An agent references skills by slug, exactly as before.
- Prompt-only skills contribute their playbook to the agent's prompt.
- An enabled skill with `mode=inline|handler` is additionally exposed as a
  synthetic function tool `skill__<slug>` with the execution `input_schema`.
  It is offered to both the native and Deep Agents harnesses.
- A call runs through `SkillRuntime.run_for_agent`; it is recorded as a
  `tool` Step under the agent Step with `input={skill, arguments}` and
  `output={result}`, after the Run gate. The result returns to the model as
  JSON instead of the old `null` display.
- The skill's `allowed_tools` is advisory Agent Skills metadata; the platform's
  agent/tool allowlist and approval policy are still enforced by `ToolRuntime`.

## Skill Studio (Library page)

`Library → Skills → New skill / Edit` opens a five-tab modal. Simple skills
need only the first two tabs; advanced fields stay out of the way.

1. **Basics** — name, slug, description (“what it does and when to use it”),
   category/version, tags, allowed tools, license, compatibility, metadata
   rows, enabled. This is the discovery surface the model sees first.
2. **Instructions** — the playbook, with a length/best-practice warning.
3. **Files** — add or upload `scripts/`, `references/`, `assets/` files; files
   open in a read-only, type-aware **Preview** by default and can be switched
   to a monospace **Edit** buffer for UTF-8 text. Script/reference/asset
   badges, file size and binary state stay visible in the rail.
4. **Execution** — choose Prompt only, Inline Python or Backend handler.
   Inline shows the entrypoint picker and JSON Schema editor; handler shows the
   live registry picker and its description/schema.
5. **Try it** — validate the unsaved draft, then provide an example argument
   JSON and run it against the same runtime as saved skills. Results show mode,
  duration, logs and JSON result or an error. This works before the
   first save.

Validation is explicit and actionable: local/schema errors plus runtime
checks (entrypoint, import allowlist, input schema, file paths) appear next to
the relevant field or in a result Callout. Saving uses the existing definition
API, so version bump and reference protection behave like other assets.

### File previews

Files are previewed entirely in the browser from the draft's bytes; rendering
a preview never executes the file or uploads it. Preview is the default and
**Edit** is one click away, so opening a Python or Markdown file starts as a
readable document instead of a wall of raw text.

| File kind | Renderer |
|---|---|
| Python, JS/TS, JSON, YAML, shell, HTML/CSS, SQL, C/C++, Go, Rust, etc. | Prism syntax highlighting with line numbers (`prism-react-renderer`) |
| JSON | parsed and pretty-printed; invalid JSON shows the parser error and a raw-text fallback |
| CSV / TSV | table from `papaparse`, row/column counts and a “First row is header” toggle; 200-row preview cap |
| XLSX | in-browser workbook via `read-excel-file`, with sheet tabs and the same data grid |
| Markdown | `react-markdown` + `remark-gfm`: headings, lists, tables, blockquotes and highlighted fenced code |
| Images (PNG/JPEG/GIF/WebP/BMP/SVG) | inline preview from a data URL |
| Other binary | file size and a hex view of the first 256 bytes; known un-previewed binary formats show a clear notice |

`files[].encoding: "base64"` is what lets XLSX, images and other binary assets
survive save/reload. Upload detects binary content in the browser (NUL byte or
invalid UTF-8), sets the encoding, and the backend validates the base64 payload
against the same 256 KiB limit. Unsaved drafts preview immediately.

## Built-in Skills 2.0 examples

Fresh workspaces seed five editable `category: examples` skills besides the
twelve prompt-only starter skills. Every example description starts with
`Example · …` and includes an explicit **“Includes:”** list, so a reader can
see the mode, files and execution setup before opening the skill. They are
tagged `example` and can be filtered in Library.

![Library — five built-in Skills 2.0 examples with their Includes descriptions](screenshots/skill-examples-library-1440-dark.png)

| Slug | Mode | Includes | Try it |
|---|---|---|---|
| `example-prompt-only-weekly-review` | Prompt only | Discovery metadata + instructions; no files, no code | — |
| `example-inline-text-stats` | Inline Python | `scripts/run.py`, `references/guide.md`, `assets/sample-input.json`, input schema, metadata | Text stats: characters, words, sentences, average word length, preview |
| `example-handler-keyword-frequency` | Handler | `text.keyword_frequency` binding, input schema, `references/guide.md`, `assets/sample-input.json` | Frequent terms in a passage |
| `example-handler-markdown-outline` | Handler | `text.markdown_outline` binding, input schema, `references/guide.md`, `assets/sample-input.json` | Headings with level, title and line |
| `example-handler-csv-profile` | Handler | `data.csv_profile` binding, input schema, `references/guide.md`, `assets/sample.csv`, `assets/sample-input.json` | Row count, columns, missing cells |

The examples cover all three execution modes, all three bundle folders and
the three built-in handlers. They remain ordinary editable definitions: open
one in Skill Studio, check its Files / Execution / Try it tabs, then attach or
copy it. Existing already-seeded workspaces are not rewritten automatically
(seeds respect deliberate edits/deletions); the examples live in
`backend/app/seed_data.py:skills_seed()` for fresh boots and can be copied
into an older workspace via the API.

## API additions

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/skills/handlers` | List trusted handler ids with schema and example |
| POST | `/api/v1/skills/validate` | Validate an unsaved Skill Studio draft `{skill}` |
| POST | `/api/v1/skills/test` | Execute an unsaved draft `{skill, arguments?}` |
| POST | `/api/v1/skills/{id}/validate` | Validate a saved skill |
| POST | `/api/v1/skills/{id}/test` | Execute a saved skill `{arguments?}` |

The existing `/skills` CRUD, attach-to-agent flow and search work unchanged.
`/skills` payloads are the `SkillInput` shape above; the `instructions` field
should contain the playbook, and `files` the bundle.

## Security notes and non-goals

- Skill files are treated as untrusted content. Path traversal, oversized
  files and non-Python entrypoints are rejected during validation.
- Inline Python uses a deny-by-default allowlist. It is not marketed as a
  container-strength sandbox; do not store secrets in skill files.
- Handler registration is a developer/code-review action, not an API call.
- `allowed_tools` does not widen access; it is compatibility metadata.
- Script execution is opt-in per skill: default skills remain prompt-only and
  existing workspaces keep working without changes.

## Verification

- `backend/tests/test_skills.py` covers built-in example coverage, rich bundle
  round-trip and sidecar pruning, base64 binary round-trip, validation errors,
  inline sandbox + blocked imports, handler runner, native agent skill-tool
  step, and the Deep Agents bridge.
- Latest full run: backend `93 passed, 3 skipped`; frontend build passes
  (1962 modules).
- Browser QA (1440×1000, dark): create a Skill Studio skill with
  `scripts/run.py`, test it inline, save, reopen, update it, and confirm the
  invalid/run results; 0 console/page errors. Screenshots:
  [Basics](screenshots/skill-studio-basics-1440-dark.png),
  [Files](screenshots/skill-studio-files-1440-dark.png),
  [Execution](screenshots/skill-studio-execution-1440-dark.png),
  [Try it](screenshots/skill-studio-test-1440-dark.png).
- File-preview QA (1440×1000 dark + light, 390×844): JSON, CSV, XLSX with
  sheet tabs, Markdown, Python, PNG and a binary fixture; invalid-JSON
  fallback, upload and Preview/Edit toggle; 0 console / page errors.
  Screenshots:
  [XLSX](screenshots/skill-file-preview-xlsx-1440-dark.png),
  [Markdown](screenshots/skill-file-preview-markdown-1440-dark.png),
  [Python](screenshots/skill-file-preview-python-1440-dark.png),
  [CSV](screenshots/skill-file-preview-csv-1440-dark.png),
  [JSON](screenshots/skill-file-preview-json-1440-dark.png),
  [light Markdown](screenshots/skill-file-preview-markdown-1440-light.png),
  [390 JSON](screenshots/skill-file-preview-json-390-dark.png),
  [invalid JSON](screenshots/skill-file-preview-invalid-json-1440-light.png).
