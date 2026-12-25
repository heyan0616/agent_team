# Crewvane — Connector Recipes (HTTP tools)

Crewvane does not ship vendor SDKs for issue trackers. GitHub and Jira are
connected through the same allowlisted `http` tool runtime used by Agents and
Workflow `tool` nodes. A recipe is an ordinary Tool definition; no Python
plugin or restart is required.

## Before you start

1. Allow the exact API host in `configs/safety.yaml`:

   ```yaml
   safety:
     allowed_http_domains:
       - "api.github.com"
       - "your-domain.atlassian.net"
   ```

   Only exact host matches are accepted. Redirects are not followed.
2. Put credentials in `.env` or `configs/security.yaml`'s process environment —
   never in the Tool definition. Values such as `Bearer ${GITHUB_TOKEN}` in
   tool headers are expanded **at execution time** from the process
   environment or the merged config env. The placeholder, not the secret, is
   what API responses persist.
3. A `permission: "write"` or `external_side_effect` tool requires approval by
   default (`safety.require_approval_permissions`). A read tool proceeds
   immediately.

Create a Tool with the normal API or the Library page:

```bash
curl -sS http://127.0.0.1:8010/api/v1/tools \
  -H 'Content-Type: application/json' \
  --data @recipe.json
```

Agents reference the resulting slug in `tools[]`. Workflow tool nodes call it
as shown below. Run/step/artifact events keep their existing structure; the
resolved secret is never included.

## GitHub: search issues (read)

```json
{
  "slug": "github-search-issues",
  "name": "GitHub · search issues",
  "implementation_type": "http",
  "permission": "read",
  "description": "Search issues and pull requests in an allowlisted GitHub repository.",
  "config": {
    "url": "https://api.github.com/search/issues",
    "method": "GET",
    "headers": {
      "Accept": "application/vnd.github+json",
      "Authorization": "Bearer ${GITHUB_TOKEN}",
      "X-GitHub-Api-Version": "2022-11-28"
    }
  },
  "input_schema": {
    "type": "object",
    "properties": {
      "params": {
        "type": "object",
        "properties": {
          "q": { "type": "string" },
          "per_page": { "type": "integer" }
        },
        "required": ["q"],
        "additionalProperties": false
      }
    },
    "required": ["params"],
    "additionalProperties": false
  }
}
```

Set `GITHUB_TOKEN` (a fine-grained PAT or GitHub App token) in `.env`. The
tool returns `{status, content_type, content, truncated, url, method}`;
`content` is the JSON response text.

## GitHub: create an issue (write, approval-gated)

```json
{
  "slug": "github-create-issue",
  "name": "GitHub · create issue",
  "implementation_type": "http",
  "permission": "write",
  "description": "Create an issue after a human approves the tool call.",
  "config": {
    "url": "https://api.github.com/repos/acme/your-repo/issues",
    "method": "POST",
    "headers": {
      "Accept": "application/vnd.github+json",
      "Authorization": "Bearer ${GITHUB_TOKEN}",
      "X-GitHub-Api-Version": "2022-11-28"
    }
  },
  "input_schema": {
    "type": "object",
    "properties": {
      "json": {
        "type": "object",
        "properties": {
          "title": { "type": "string" },
          "body": { "type": "string" },
          "labels": { "type": "array", "items": { "type": "string" } }
        },
        "required": ["title"],
        "additionalProperties": false
      }
    },
    "required": ["json"],
    "additionalProperties": false
  }
}
```

In a Workflow, call it from a `tool` node:

```json
{
  "id": "create",
  "type": "tool",
  "tool": "github-create-issue",
  "config": {
    "arguments": {
      "json": { "title": "Investigate checkout timeout", "body": "Raised by the Crewvane workflow." }
    }
  }
}
```

The run enters `WAITING_APPROVAL` before the HTTP call. Approve through
`POST /api/v1/runs/{run_id}/approvals/{approval_id}`; a rejection means no
request is made.

## Jira Cloud: search and create issues

Create an Atlassian API token and store the Base64 value of
`your-email@example.com:your-api-token` as `JIRA_API_TOKEN_BASE64` (for
example `printf '%s' 'you@example.com:token' | base64`). Then:

```json
{
  "slug": "jira-search-issues",
  "name": "Jira · search issues",
  "implementation_type": "http",
  "permission": "read",
  "config": {
    "url": "https://your-domain.atlassian.net/rest/api/3/search",
    "method": "GET",
    "headers": {
      "Accept": "application/json",
      "Authorization": "Basic ${JIRA_API_TOKEN_BASE64}"
    }
  },
  "input_schema": {
    "type": "object",
    "properties": {
      "params": {
        "type": "object",
        "properties": {
          "jql": { "type": "string" },
          "maxResults": { "type": "integer" }
        },
        "required": ["jql"],
        "additionalProperties": false
      }
    },
    "required": ["params"],
    "additionalProperties": false
  }
}
```

For a write recipe, use
`"url": "https://your-domain.atlassian.net/rest/api/3/issue"`,
`"method": "POST"`, the same Authorization header and
`"permission": "write"`. Supply Jira's payload under `json`, for example
`{"fields":{"project":{"key":"ENG"},"issuetype":{"name":"Task"},"summary":"..."}}`.
Jira Cloud's API v3 description field expects Atlassian Document Format; keep
the summary plain and include an ADF `description` when needed.

## Verification and operations

The offline integration suite exercises the same mechanism without calling
GitHub or Jira: a localhost receiver checks the resolved `Authorization`
header, the posted JSON, allowlist rejection, the write approval gate, and
that the secret never appears in a run snapshot or its events.

```bash
.venv/bin/python -m pytest backend/tests/test_integrations.py -q
```

Common failures:

| Error | Fix |
|---|---|
| `Domain is not in the HTTP allowlist` | Add the exact hostname to `safety.allowed_http_domains` and restart. |
| `tool_secret_missing` | Export the referenced variable in the process environment or `.env`, then restart. |
| Run stays `WAITING_APPROVAL` | A write/side-effecting tool is waiting for an approval decision. |
| HTTP 4xx/5xx from the provider | Crewvane reports `tool_execution_failed` with the upstream status; check the token scopes and payload shape. |
| `HTTP request failed` | Check DNS, TLS and that the host is reachable from the API process; redirects are intentionally not followed. |

