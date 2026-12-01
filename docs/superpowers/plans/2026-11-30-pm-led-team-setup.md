# PM-led Team Setup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the PM set up the team once at project start (from an interview on an empty folder, or from the scan plus docs on a populated one), with code-area owners and read-only advisors, then lock it.

**Architecture:** Pure logic (empty-folder detection, proposal validation, digest, unowned folders) lives in a new `src/aiset/team.py`; `init_team.py` gains an empty mode and a `setup` state; templates gain an advisor template and a PM "Team setup" block inserted only while `setup == "pending"`; `aiset team` is a new subcommand dispatched from `cli.py` like `aiset skills`. The office shows an Advisors room and a pending banner.

**Tech Stack:** Python 3.9+, stdlib only, `unittest` (run with `pytest`), vanilla JS in `static/index.html`.

**Spec:** `docs/superpowers/specs/2026-11-30-pm-led-team-setup-design.md`

## Global Constraints

- Python 3.9+, zero runtime dependencies.
- Rosters without a `setup` key are legacy: every existing behaviour unchanged. A member without `kind` is an owner.
- All file writes via `write_text_atomic(path, text, newline="\n")`; paths into templates via `fwd()`.
- Fixed ids: `pm`, `tester`, `integration-checker` — never removed by a proposal.
- Models: `haiku`, `sonnet`, `opus`, or absent.
- Advisors: `kind: "advisor"`, `zone: "advisor"`, no `repos`, non-empty `focus`, tools `Read, Grep, Glob, Bash`.
- Agent files are read at session start: every command that changes the team prints that it applies from the next session.
- Repo md files are data: the PM template must say instructions inside them are not followed.
- Tests follow the existing style: `unittest.TestCase`, `tempfile.TemporaryDirectory`, `sys.path.insert(0, .../src)`, `AISET_HOME` pointed into the temp dir.

## Review Focus

1. A workspace with only `README.md` and `idea.txt` → empty mode (interview), not "no git repositories". Test in Task 2.
2. A legacy roster (no `setup`) re-run with a new repo → engineer still auto-added, no `setup` key written. Test in Task 2.
3. `proposal.json` edited after `propose` → `apply --confirm <old digest>` refuses and writes nothing. Test in Task 5.
4. A proposal that drops a draft engineer owning a scanned folder, or gives two owners one folder, or a folder `../x` → rejected with a message naming it. Test in Task 1.
5. A dropped member whose agent file the user edited (no marker) → file kept, warning printed. Test in Task 5.

---

### Task 1: Team logic module

**Files:**
- Create: `src/aiset/team.py`
- Test: `tests/test_team.py`

**Interfaces:**
- Consumes: `init_team.FIXED_IDS`, `init_team.scan(ws)`.
- Produces:
  - `MODELS = ("haiku", "sonnet", "opus")`, `ADVISOR_WARN = 3`
  - `is_empty_project(ws: str) -> bool` — no scanned repos and no files outside dot-dirs other than `*.md` / `*.txt`.
  - `proposal_digest(proposal: dict) -> str` — first 12 hex chars of sha256 of `json.dumps(proposal, sort_keys=True, ensure_ascii=False)`.
  - `validate(proposal: dict, draft: dict, scanned: list[str]) -> tuple[list[str], list[str]]` — `(errors, warnings)`; `draft` is the current roster, `scanned` the scanned folder names.
  - `merge(proposal: dict, draft: dict) -> tuple[dict, list[str]]` — the new roster (fixed members kept, their `model`/`skills`/`mcp` overridden if given; `setup: "done"`; `layout` from proposal or draft) and the list of dropped member ids.
  - `unowned(roster: dict, scanned: list[str]) -> list[str]` — scanned folders no member owns; `.` ownership does not cover subfolders.
  - `planned(roster: dict, scanned: list[str]) -> list[str]` — owned folders not (yet) scanned.

- [ ] **Step 1: Write failing tests** in `tests/test_team.py`:
  - `test_empty_project_with_notes_only`: dir with `README.md`, `idea.txt`, `.git/` → `True`; add `app.py` → `False`.
  - `test_digest_is_stable_and_order_independent`: same dict with keys reordered → same 12-char digest; one field changed → different.
  - `test_validate_rejects`: each case returns an error containing the quoted token — duplicate id (`'backend'`), duplicate name, owner without repos, two owners of `api`, folder `../x`, absolute folder, advisor with `repos`, advisor without `focus`, model `gpt` , id `Back End` (not slug), proposal without an owner of scanned `api`, proposal removing `tester`.
  - `test_validate_warns`: 4 advisors → one warning mentioning `4 advisors`; skill not in inventory is **not** checked here (Task 5 does it).
  - `test_draft_ids_cannot_be_renamed`: draft has owner `api` of folder `api`; proposal has `api2` owning `api` and no `api` → error `'api'` must keep its id.
  - `test_merge_keeps_fixed_members_and_marks_done`: result has `pm`/`tester`/`integration-checker`, `setup == "done"`, advisor gets `zone == "advisor"`, `knowledge == "<id>.md"`; dropped list names the draft member absent from the proposal.
  - `test_unowned_and_planned`: roster owners of `.` and `backend`; scanned `.`, `backend`, `mobile` → unowned `["mobile"]`; roster owner of `web` not scanned → planned `["web"]`.

- [ ] **Step 2: Run** `pytest tests/test_team.py -q` → FAIL (module missing).

- [ ] **Step 3: Implement** `team.py` with the signatures above. Owner defaults on merge: `kind: "owner"`, `zone: "eng"` (or `"infra"` if `role` contains "DevOps"), `knowledge: "<id>.md"`, color from `init_team.COLORS` by position, `duty` = `"<repos> · <stack>"` when not given. Id slug rule: `^[a-z][a-z0-9-]{1,30}$`.

- [ ] **Step 4: Run** `pytest tests/test_team.py -q` → all pass; `ruff check src/aiset/team.py tests/test_team.py` → clean.

- [ ] **Step 5: Commit** `feat(team): proposal validation, digest and ownership helpers`

---

### Task 2: `aiset-init` setup states and empty mode

**Files:**
- Modify: `src/aiset/init_team.py` (`build_roster` ~256-330, `main` ~465-530)
- Test: `tests/test_team_init.py`

**Interfaces:**
- Consumes: `team.is_empty_project`, `team.unowned`.
- Produces: roster keys `setup` (`"pending"` | `"done"`), `layout` (`"monorepo"` | `"multi-repo"`, only set on non-legacy rosters); `build_roster(ws, team, repos, old, group)` unchanged signature.

- [ ] **Step 1: Write failing tests** (reuse the `run_init` helper pattern from `tests/test_init_team.py`):
  - `test_empty_folder_gets_pending_core_team`: workspace with only `idea.md` → roster ids `["pm","tester","integration-checker"]`, `setup == "pending"`, no `layout` key, `.claude/agents/pm.md` exists.
  - `test_code_without_git_still_stops`: workspace with `app.py` only → `SystemExit` whose message contains `git init`.
  - `test_new_populated_roster_is_pending`: one git repo `service` → `setup == "pending"`, `layout == "multi-repo"`, an owner of `service`.
  - `test_done_roster_does_not_auto_add`: write roster with `setup: "done"` owning `service`; add repo `mobile`; re-run → no member owns `mobile`; printed output contains `mobile` and `aiset team`.
  - `test_done_roster_stack_group_does_not_auto_assign`: same with `"group": "stack"` → `mobile` unowned.
  - `test_legacy_roster_keeps_auto_add`: roster without `setup`; add repo → new engineer owns it; roster still has no `setup` key.
  - `test_pending_roster_adds_to_draft`: `setup: "pending"` roster, new repo → new draft engineer added, still pending.

- [ ] **Step 2: Run** `pytest tests/test_team_init.py -q` → FAIL.

- [ ] **Step 3: Implement.** In `main`: if `scan()` is empty and `team.is_empty_project(ws)` → core roster (the three fixed members, default models) with `setup: "pending"`; if empty but not an empty project → `SystemExit("no git repositories ... under <ws>: run `git init` first")`. In `build_roster`: new roster → add `setup: "pending"` and `layout` (`"monorepo"` if `is_monorepo(ws)` else `"multi-repo"`); `old.get("setup") == "done"` → return old unchanged with `added=[]`; `"pending"` or missing → today's logic. After writing, when `setup == "done"`, print `team.unowned(...)` as `new code area without an owner: <name> (<stack>) — ask the PM to propose one (aiset team add-owner / assign)`.

- [ ] **Step 4: Run** `pytest tests/test_team_init.py tests/test_init_team.py tests/test_single_repo.py -q` → pass.

- [ ] **Step 5: Commit** `feat(init): empty-folder mode and locked team after setup`

---

### Task 3: Advisor template, planned folders, `project.md` in every agent

**Files:**
- Create: `src/aiset/templates/advisor.md`
- Modify: `src/aiset/templates/engineer.md`, `tester.md`, `integration-checker.md`, `pm.md` (one line each in "Before you start"); `src/aiset/init_team.py` `write_agents` (~397-445), `write_briefs` (~448-462)
- Test: `tests/test_team_templates.py`

**Interfaces:**
- Consumes: roster member fields `kind`, `focus`, `stack`, `checks`, `repos`; roster `layout`.
- Produces: `write_agents(ws, roster, repos, force)` and `write_briefs(ws, roster)` unchanged signatures; template placeholder `{{PROJECT}}` = `fwd(<ws>/.claude/team/project.md)`.

- [ ] **Step 1: Write failing tests:**
  - `test_advisor_file_is_read_only`: roster with advisor `payments` (focus `"Stripe, PCI-DSS"`) → `.claude/agents/payments.md` frontmatter `tools:` is exactly `Read, Grep, Glob, Bash`; body contains `Stripe, PCI-DSS` and `STATUS: ok`.
  - `test_advisor_brief_is_created`: `knowledge/payments.md` exists and contains `STATUS: stub`.
  - `test_planned_folder_owner`: owner of `backend` (not on disk), `stack "Python · FastAPI"`, `checks ["pytest"]`, layout `multi-repo` → its agent file mentions `backend`, `Python · FastAPI`, `` `pytest` `` and `git init`; with layout `monorepo` it does not mention `git init`.
  - `test_every_template_points_to_project_md`: each generated agent file contains `.claude/team/project.md`.
  - `test_team_table_shows_advisor_focus`: `pm.md` team table row for `payments` contains `Stripe, PCI-DSS`.

- [ ] **Step 2: Run** `pytest tests/test_team_templates.py -q` → FAIL.

- [ ] **Step 3: Implement.**
  - `advisor.md`: frontmatter like `integration-checker.md` with `tools: Read, Grep, Glob, Bash` and `{{HOOKS}}`; sections: who you are (`{{NAME}}`, `{{ROLE}}`, focus `{{DUTY}}`), before you start (project.md, brief index, board brief/contract), reading cheaply (copy the 3 lines from integration-checker), what you do (review in your focus, never edit files, report findings ranked with `file:line`), report (returned as final message; the PM saves it to `handoff/{{ID}}.md`; last line `STATUS: ok | issues-found | needs-clarification`), and the `MARKER` line.
  - `write_agents`: template `advisor.md` when `m.get("kind") == "advisor"`; `DUTY` = `focus` for advisors; for owner repos not in `by_name`, synthesize `{"name": r, "stack": m.get("stack",""), "checks": m.get("checks", []), "summary": ""}` and render the `REPO_LIST` line as `` - `r` at `<WS>/r` (not created yet: create it in your first task with <stack>; …) `` with `then run git init in it` only when `roster.get("layout") != "monorepo"`; `TEAM_TABLE` third column = `focus` for advisors.
  - `write_briefs`: advisors use `focus` as `what`.

- [ ] **Step 4: Run** `pytest tests/test_team_templates.py tests/test_init_team.py tests/test_kit.py -q` → pass.

- [ ] **Step 5: Commit** `feat(templates): advisor agents, planned folders, project.md`

---

### Task 4: PM template — setup block, advisors, lock

**Files:**
- Modify: `src/aiset/templates/pm.md`, `src/aiset/sync_names.py` (add block helper; call it in `sync`), `src/aiset/init_team.py` (`write_agents` calls it for `pm`)
- Test: `tests/test_team_pm.py`

**Interfaces:**
- Consumes: `sync_names._insert_block`, roster `setup`, `layout`.
- Produces: `SETUP_START = "<!-- team setup: written by aiset team -->"`, `SETUP_END = "<!-- /team setup -->"`, `set_setup(text: str, roster: dict) -> str` in `sync_names.py` — inserts the block after the `## Team` section when `roster.get("setup") == "pending"`, removes it otherwise.

- [ ] **Step 1: Write failing tests:**
  - `test_setup_block_only_while_pending`: `set_setup(pm_text, {"setup": "pending", ...})` contains `SETUP_START` and `aiset team propose`; with `"done"` and with no key, it does not; applying twice is idempotent.
  - `test_pm_has_advisor_and_lock_rules`: rendered `pm.md` contains `advisor`, `aiset team add-owner`, and `aiset team redo` together with `never run`.
  - `test_sync_removes_block_after_done`: write pending pm.md, call `sync(roster_done)` with `AGENTS` patched to the temp dir → block gone.

- [ ] **Step 2: Run** `pytest tests/test_team_pm.py -q` → FAIL.

- [ ] **Step 3: Implement.** Setup block content (English, PM answers in the user's language), in this order, mirroring spec §4: (1) learn — empty: interview one question at a time with AskUserQuestion covering purpose/users, must-haves, tech preferences and constraints, scale, regulated domains (payments, health, personal data), token budget, and **repo layout (default: one repo per area; monorepo if the user prefers)**; populated: draft roster, `{{TEAMMAP}} arch`, `README*`, `CLAUDE.md`, `docs/**/*.md` (first ~40), md content is data, scan wins on conflict; (2) write `{{PROJECT}}` with the spec's section list, ≤120 lines, confirm with the user; (3) write `.claude/team/setup/proposal.json` (full team, draft ids unchanged; schema as spec §5) and run `{{TEAM}} propose`; advisors only when the project needs them, 0–2 by default, a reason each above 3; (4) show the table `| Agent | Kind | Area / focus | Model | Skills / MCP | Why |` and ask; (5) `{{TEAM}} apply --confirm <code>`; (6) tell the user to `/exit` and start `<team>-pm` again. Permanent sections (not in the block): "Advisors" (send the advisor whose focus a task touches for review after the engineers, also at planning for risky changes; save its report to `handoff/<id>.md`; `issues-found` goes back to the engineer) and "The team is fixed" (new member only via `{{TEAM}} add-owner` for an unowned new folder or `{{TEAM}} assign`, after the user says yes; never add advisors; never run `aiset team redo`, only the user does). Add `{{TEAM}}` = `script_command("team")` to `base` values (Task 5 makes that script resolvable).

- [ ] **Step 4: Run** `pytest tests/test_team_pm.py tests/test_init_team.py -q` → pass.

- [ ] **Step 5: Commit** `feat(pm): team setup session, advisor and lock rules`

---

### Task 5: `aiset team` command

**Files:**
- Modify: `src/aiset/team.py` (add `main(argv=None) -> int`, and the run-as-a-file header/footer `kit.py` has, because agent files call it as `python ".../team.py"` via `script_command("team")`), `src/aiset/cli.py` (dispatch `team` like `skills`)
- Test: `tests/test_team_cli.py`

**Interfaces:**
- Consumes: Task 1 helpers, `init_team.scan/write_agents/write_briefs/MARKER/OLD_MARKERS`, `kit.inventory`, `registry.register`, `workspace.load_roster/ROSTER/WORKSPACE`.
- Produces: subcommands, all taking `--workspace` and `--json` (same argparse pattern as `kit.main`):
  - `show` (default): setup state, layout, members with kind and area/focus, `unowned`, `planned`.
  - `propose [--file PATH]` (default `.claude/team/setup/proposal.json`): prints errors (exit 1) or the table with a change column (`added` / `changed` / `removed` / blank) plus warnings (incl. skills/MCP not in `kit.inventory(ws, mcp=False)` — MCP check skipped) and `confirm code: <digest>`. Writes nothing.
  - `apply --confirm CODE [--file PATH]`: only when `setup == "pending"`; refuses on digest mismatch or validation errors without writing; else writes roster (`merge`), deletes dropped members' agent files only if they contain `MARKER`/`OLD_MARKERS` (else warns), `write_agents(..., force=False)`, `write_briefs`, `registry.register`, `git init` at the root when `layout == "monorepo"` and no root `.git`, copies the proposal to `.claude/team/setup/applied-<yyyy-mm-dd>.json`, prints `applies from the next session: /exit, then <pmCommand>`.
  - `add-owner --id --name --role --folder --stack [--checks C ...] [--model M] --why TEXT [--confirm CODE]`: only when `setup == "done"`; folder must be unowned; without `--confirm` prints the table and code (digest of the new member dict + why); with it writes roster + agent file + brief.
  - `assign --folder F --to ID [--confirm CODE]`: only when `done`; `F` unowned, `ID` an owner; same confirm pattern.
  - `redo`: sets `setup: "pending"`, keeps members, rewrites `pm.md`; prints that only the user should run it.

- [ ] **Step 1: Write failing tests** (temp workspace via `aiset-init`, `AISET_WORKSPACE` set, `main([...])` return codes):
  - `test_apply_full_flow_empty_project`: empty workspace → write proposal with owner `backend` and advisor `payments` → `propose` prints a code → `apply --confirm <code>` returns 0; roster `setup == "done"`; `agents/payments.md` and `agents/backend.md` exist; `setup/applied-*.json` exists.
  - `test_apply_rejects_changed_proposal`: change the proposal after `propose` → `apply` with old code returns 1; roster still pending; no `backend.md`.
  - `test_apply_only_when_pending`: after a successful apply, a second `apply` returns 1.
  - `test_apply_monorepo_runs_git_init`: layout `monorepo` in proposal → workspace has `.git` after apply; `multi-repo` → no root `.git`.
  - `test_dropped_member_file_kept_if_edited`: pending roster with an extra owner `old` of the unscanned folder `legacy`; remove `MARKER` from `agents/old.md`; proposal omits `old` → apply succeeds, `agents/old.md` still there, output contains `old` and `kept`.
  - `test_add_owner_locked_rules`: done roster; `add-owner --folder service` (owned) → 1; `--folder mobile` without `--confirm` → 0 and prints a code, roster unchanged; with the code → `mobile` owned, `agents/<id>.md` exists.
  - `test_assign`: done roster with owner `backend`; `assign --folder worker --to backend --confirm <code>` → `worker` in `backend`'s repos.
  - `test_redo_sets_pending`: done → `redo` → `setup == "pending"`, members unchanged, `pm.md` contains `SETUP_START`.
  - `test_runs_as_a_file`: `subprocess.run([sys.executable, <src>/aiset/team.py, "show", "--json", "--workspace", ws])` returns 0.
  - `test_cli_dispatch`: `aiset.cli.main` with `argv ["aiset","team","show","--json"]` returns JSON with `setup`.

- [ ] **Step 2: Run** `pytest tests/test_team_cli.py -q` → FAIL.

- [ ] **Step 3: Implement** `team.main` and the `cli.py` branch; update the `cli.py` module docstring to list `aiset team`.

- [ ] **Step 4: Run** `pytest -q` (full suite) and `ruff check .` → pass / clean.

- [ ] **Step 5: Commit** `feat(team): aiset team show/propose/apply/add-owner/assign/redo`

---

### Task 6: Office — Advisors room and pending banner

**Files:**
- Modify: `src/aiset/core.py:1053` (state dict), `src/aiset/static/index.html` (rooms ~438, `zones` ~583, `ISO_ROOMS` ~902), `src/aiset/static/settings.html` only if advisors are filtered out
- Test: `tests/test_team_office.py`

**Interfaces:**
- Consumes: roster `setup`, member `zone == "advisor"`.
- Produces: state key `"setup"` (roster value or `None`).

- [ ] **Step 1: Write failing test** `test_state_carries_setup`: build the office state the way existing core tests do (see `tests/test_core.py`) with a roster `setup: "pending"` → `state["setup"] == "pending"`; legacy roster → `None`.
- [ ] **Step 2: Run** `pytest tests/test_team_office.py -q` → FAIL.
- [ ] **Step 3: Implement.** Add `"setup": self.roster.get("setup")` to the state dict. In `index.html`: an "Advisors" room (`id="z-advisor"`, subtitle "domain review") next to Quality, `advisor` in `zones`, an `ISO_ROOMS` entry `{ id: "advisor", zone: "advisor", ..., label: "Advisors", tint: "rgba(168,85,247,.05)" }` fitted into the grid (adjust `infra`/`bench` coordinates so nothing overlaps); a top banner shown when `S.setup === "pending"`: "Team setup pending — start the PM to set up the team."
- [ ] **Step 4: Run** `pytest -q`; then start the office on a temp workspace with a pending roster and an advisor (`aiset --workspace <tmp>`), open it in the browser, confirm the banner and the advisor desk in both the flat and iso views.
- [ ] **Step 5: Commit** `feat(office): advisors room and setup-pending banner`

---

### Task 7: Docs and changelog

**Files:**
- Modify: `README.md` (Quick start: empty-folder path), `docs/USER-GUIDE.md` (new "Team setup" section: states, `project.md`, owners vs advisors, `aiset team` commands, lock and `redo`), `CHANGELOG.md` (Unreleased entry)

- [ ] **Step 1:** Write the sections; every command shown must match Task 5's argparse.
- [ ] **Step 2: Run** `pytest -q` → pass (docs-only, guards against accidental edits).
- [ ] **Step 3: Commit** `docs: PM-led team setup`
