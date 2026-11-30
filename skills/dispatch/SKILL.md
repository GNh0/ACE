---
name: dispatch
description: 개발 작업을 서로 겹치지 않는 조각으로 나눠 Claude Code·Codex CLI에 맡기고, 남은 사용량과 작업 종류로 호스트·모델·추론 등급을 고르고, 돌아온 diff를 ACE review·검사기로 확인한 뒤 조각별 호스트·모델·추론·토큰·결과 표로 보고한다. "나눠서 시켜줘", "코덱스한테 맡겨"라고 할 때뿐 아니라, 말하지 않아도 작업(또는 조각)에 더 잘 맞는 플랫폼·모델이 지금 호스트가 아닐 때 사용한다. 이 대화의 맥락이 꼭 필요한 일과 같은 파일을 고치는 조각만 지금 호스트에 남긴다. 어느 호스트에서 실행해도 Claude·Codex에 맡긴다. Antigravity에는 맡기지 않는다(헤드리스 실행이 할당량을 더 빨리 쓴다).
---

# ACE dispatch

The agent running this skill is the **orchestrator** (Claude Code, Codex or Antigravity). It splits the task, hands pieces to Claude Code and Codex through their CLIs, then reviews and reports.

**Antigravity is not a worker** (since 2026-11-30): every headless `agy -p` run starts with a cold prompt cache, and users reported it burning the subscription quota 2.5–7× faster than interactive use; wrapping `agy -p` is also a grey area in its terms. The script refuses a piece with `"host": "agy"`. Antigravity may still orchestrate (it dispatches to Claude and Codex), and the user keeps it for interactive questions in an Orca tab. All calls go through one script, so the flow is the same on every host:

`python -B <ACE>/skills/dispatch/scripts/dispatch.py <usage|skills|run|collect|review|ledger|whoami>` (`<ACE>` = this plugin's folder; standard-library Python).

## 1. Read usage

`dispatch.py whoami` → the orchestrator's host. `python -B <ACE>/skills/credit/scripts/credit_run.py status` → whether the organization's API credit is usable (`route: credit`; [credit](../credit/SKILL.md)). `dispatch.py skills` → the skills each host has right now and the ones only one host has, read fresh every time (a skill installed later shows up at once): Claude's list is what Claude Code itself reports at start (built-in and account skills included, no model turn), Codex from its skill folders and enabled plugins (Antigravity's are listed too, but it takes no pieces). Run it for every task; never route from a remembered list. `dispatch.py usage` → used % and reset per window: Claude 5-hour/weekly, Codex weekly (+ `config.toml` model/effort); Antigravity only with `--host claude,codex,agy`. `unknown` = could not be read; `cached <time>` = the last good read (live read failed). Run it once per task, in the background. No credentials are read.

## 2. Split

Follow [work](../work/SKILL.md) for the instruction list. Each piece gets:
- `files`: an explicit file scope (paths or globs inside `dir`). **No two pieces edit the same file**: the script refuses overlapping scopes. Read-only pieces set `read_only: true` and need no scope.
- a self-contained prompt: goal, files, the rules to follow (name the ACE skills, such as `ace:sql`, and the reference files), the done criteria. The worker never sees this conversation.
- `needs_db: true` only when it must read a DB. DB MCP servers stay off otherwise. Writes to live DBs are never part of a piece.

Keep a piece here (no dispatch) when it is a few tool calls, needs the conversation's context, or touches the files another piece edits.

## 3. Choose host, model, effort

Pick by kind first — a piece that needs a host-only skill goes to that host, whoever is orchestrating — then headroom (the host with the most remaining % in the window that resets last). When the best fit is the orchestrator's own host, do that piece here without dispatching (a run on the own host only when the user asks: `"allow_self": true`):

| Piece | First choice | Then |
| --- | --- | --- |
| Big multi-file feature, refactor, migration (many `.cs`/`.sql`) | Codex `gpt-6.2-sol`, effort `high` (`xhigh` for hard logic) | Claude `claude-opus-5-5` high |
| ACE rule maintenance, analysis, review, SP with the user's style rules | Claude `claude-opus-5-5` (effort `high`) | Codex |
| Read-only batch (list, find, summarise, count) | Claude `claude-haiku-5-5` (on the credit) | Codex effort `low` |
| Self-contained edit piece (one area, clear spec) | Codex effort `medium` | Claude `claude-sonnet-5-5` |
| Review of a finished diff (read-only) | A host **other than the one that wrote it** (see 5) | the orchestrator, when it did not write it |
| Needs a skill only one host has (`dispatch.py skills`) | That host, with `"skills": ["<name>"]` (the plan is refused if the host lacks it) | — (none other has it; say so if that host is unusable; a skill only Antigravity has cannot be dispatched) |
| Image generation or editing | The host whose `dispatch.py skills` list has an image-generation skill (2026-11: Codex `imagegen`, built-in `image_gen` on the subscription), as an editing piece whose `files` cover the output (e.g. `images/*.png`) | — |
| Second opinion on a design, planning (read-only) | The host that is not the orchestrator: Codex effort `high`, or Claude `claude-opus-5-5` high | the orchestrator itself, saying so |

**Billing (Claude pieces)**: `"billing": "auto"` (default) runs the piece on the organization's API credit while the [credit](../credit/SKILL.md) key is registered and the credit is not marked exhausted, else on the subscription. A credit piece is a different account, so a Claude orchestrator dispatches Claude pieces on the credit instead of keeping them here: this keeps the orchestrator's subscription for this conversation. `"credit"` refuses the plan when the credit is not usable; `"sub"` forces the subscription. "credit balance is too low" marks the credit exhausted (credit state, retried after 24 h) and an `auto` piece that changed nothing re-runs on the subscription. Credit runs are also booked in the credit ledger.

**Billing (Codex pieces)**: `"credit"` runs `codex exec` on the OpenAI API key of the user's Codex APIs launcher: its DPAPI vault (`openai_vault` in the local `~/.claude/ace/credit.json`; none set → Codex stays on its subscription) is decrypted per run and the key goes only into that run's `CODEX_API_KEY`; the ChatGPT login is untouched and the key is never printed or written. `"auto"` (default) is API first, balanced: when the subscription's weekly window resets within 48 h with more than 40 % left, that headroom is used first. `insufficient_quota` marks the API exhausted for 24 h and an `auto` piece that changed nothing re-runs on the subscription. The report shows `OpenAI API` (no cost figure: Codex does not return one; see the Platform usage page).

Move a piece off a host whose window is above ~85 % used or `unknown`. Codex's default is the `config.toml` value, which the script reads and never writes.

## 4. Run

Write `plan.json` next to the work (format in the script header): `{"task", "decisions", "cwd", "pieces": [{"id", "host", "model", "effort", "dir", "files", "read_only", "needs_db", "timeout", "prompt" | "prompt_file", "resume", "billing", "via"}]}`.

- **`decisions`**: write it every time: what the user asked and decided in this conversation that the pieces depend on (names, rules, corrections, what not to touch), in a few lines. The worker never sees this conversation.
- The script adds a **context block** to every new brief: `decisions`, the orchestrator's memory to read (Claude `~/.claude/projects/<key>/memory/MEMORY.md`; Codex `~/.codex/memories/memory_summary.md`, `AGENTS.md` inlined), the ACE state file of `cwd` inlined (≤ 3000 chars), the orchestrator's transcript path (search only), and this ACE folder (the worker reads the orchestrator's ACE version, not its own install).
- **Base instructions**: Codex runs with `model_instructions_file` = `base/codex.md` (replaces Codex's default instructions: read before editing, scoped minimal changes, verify, report faithfully, no destructive actions, DB guard, Korean, ACE skills; tools and sandbox stay Codex's). Claude keeps its default prompt plus `--append-system-prompt` `base/claude-append.md`, never `--system-prompt`.
- **Via Orca** (`"via": "orca"`, only in a session Orca started: `ORCA_CLI_COMMAND` is set): for Codex pieces and subscription Claude **editing** pieces the user wants to watch or talk to in Orca. `run` does not start them: it writes `prompt.md` (Codex's ACE base rules lead the brief, since Orca cannot set them), keeps a before-snapshot, and prints one `orca orchestration worker-start … --spec-file …` line per piece. Load the `orchestration` skill (`orca skills get orchestration`), start those workers together from one shell command, and **end the turn**; Orca wakes you on `worker_done`. Then save the worker's report to a file and run `dispatch.py collect <out> <id> --final-file <report> --dispatch <dispatch id>` (add `--failed "<reason>"` when the worker reported failure) for the diff, scope check and log; a piece is collected once (`--again` to redo). An Orca piece's `dir` must be the current Orca workspace. Read-only pieces and credit pieces stay `cli` (Orca cannot enforce read-only or bill to the API key; its accounts are sign-ins). Orca workers keep the user's MCP servers; the ACE live-DB guard hook still applies. Without Orca, or when nobody will watch, use `cli`.
- **Follow-ups** on a piece set `"resume": "<its session id>"` (from `result.json`): the worker continues its own session (`codex exec resume`, `claude --resume`) and the context block is not repeated.
1. `dispatch.py run plan.json --dry-run`: validates (hosts exist, scopes don't overlap, no self host, an editing piece has a scope) and prints the commands.
2. `dispatch.py run plan.json --out <folder>` **in the background**; pieces run in parallel, headless, in their `dir` (exact commands in the script header). Don't poll.
3. Per piece: `prompt.md`, `raw.jsonl` (trace), `final.md`, `diff.patch`, `result.json` (status, changed files, outside scope, tokens, duration, worker session id); `summary.md` per run; one line per piece in `~/.claude/ace/dispatch/ledger.jsonl`.
4. **The log is the record**: exec/print runs do not appear in the Codex app's (or the other hosts') chat lists. Each run writes `~/.claude/ace/dispatch/<yyyymmdd-hhmm>-<task>.md`: request, host/model/effort, final answer, changed files, check, session id and how to reopen it (`codex resume <id> -C <dir>`, `claude --resume <id>`). For project work `dir` is the project folder itself, never a temp copy.

## 5. Check every returned diff

A piece is accepted only after it passes, whatever its final message claims:
- `status` is `done`. `timeout`/`error` → rerun smaller or do it here. `scope-violation` → the files outside scope are reverted or explained before anything else.
- **Cross-platform review**: the review is never done by the platform that wrote the change, because a model misses its own mistakes. A piece written by another host is reviewed here. A change written by the orchestrator's own platform (a piece kept here, or a Claude worker under a Claude orchestrator) gets one extra read-only review piece on the other platform (Codex under a Claude orchestrator, Claude under Codex; when that host is above ~85 % or `unknown`, say the cross review was skipped and do the fresh-eyes review here): its prompt holds the `diff.patch` path, the changed files, the request and `decisions`, and asks for findings by the [review](../review/SKILL.md) rules with file:line evidence and no edits. Its findings are verified here before anything is fixed. Skip it only for a change of a few lines, and say so in the report.
- Read `diff.patch` whole. Run the [review](../review/SKILL.md) skill on the changed files (fresh-eyes review; Claude Code can use the `ace-reviewer` agent), plus the checkers: `check_sql.py` for `.sql`, `check_designer.py` for `.cs`, with `--original` from the snapshot (the `a/` side of the diff).
- SQL that must run: the execution evidence of [sql verify](../sql/references/verify.md) is the orchestrator's job, never the worker's word.
- Conflicts between pieces (one renamed what another calls) → fix here.

Record each piece's check status with `dispatch.py review <out> <id> "통과" | "수정 후 통과" | "반려 (이유)"` (rewrites the summary and the log).

## 6. Report (Korean)

| 조각 | 호스트 / 모델 / 추론 | 결제 | 결과 | 변경 파일 | 토큰 | 검사 | 세션 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| id: one-line job | codex / gpt-6.2-sol / high | 구독 | done 312s | `A.cs`, `B.sql` | 48,120 (in 40,002 / out 8,118) | 통과 (check_sql PASS 31/31) | `codex resume <id>` |
| id: one-line job | claude / claude-sonnet-5-5 / - | 크레딧 $0.41 | done 95s | `C.cs` | … | 통과 (Codex 교차 리뷰) | `claude --resume <id>` |

End with one line `처리: 크레딧 $<sum of credit pieces> + 구독(<hosts>)`. Then the log path, the usage after the run (`dispatch.py usage`), what was redone here and why, and what is not verified. `dispatch.py ledger` shows past pieces (time, task, host, model, effort, tokens, result).

Lessons: [references/lessons.md](references/lessons.md) (override the rules above).

## Self-check

- [ ] usage and credit status read; no host above ~85 % or `unknown` given a big piece; Claude pieces billed to the credit while it is usable
- [ ] scopes disjoint; dry run passed; no live-DB write in any prompt; `decisions` written; no Antigravity piece
- [ ] every diff reviewed by a platform other than its writer (or the skip stated)
- [ ] every diff read, reviewed and checked (`ACE-CHECK` lines pasted), out-of-scope changes handled
- [ ] report table with host / model / effort / tokens / check status
