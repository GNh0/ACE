# Credit key setup and behavior

Read this only when `credit_run.py status` reports `key: missing` or `key: invalid`, or when troubleshooting credit fallback or ledger behavior.

## Key setup

The agent never creates, reads, types, or stores the key. Only the user creates and enters it.

1. If the user already asked to set up the key or open the Console/key page, run `credit_run.py setup --open` directly without asking again. Otherwise ask once: `"크레딧을 쓰려면 Console API 키가 필요합니다. 발급 페이지를 열까요?"` and run `credit_run.py setup --open` on yes.
2. Instruct the user to select the credit-holding organization, create a key, copy it, and run in their own terminal (hidden input, saved to the user environment variable):

   ```powershell
   powershell -ExecutionPolicy Bypass -File "<ACE>\skills\credit\scripts\register_key.ps1"
   ```

   Off Windows: add the variable directly to their shell profile.
3. After completion, verify `status` shows `key: valid` and continue. Never ask the user to paste the key in chat; if pasted, tell them to revoke it in Console and register a new one.

## Behavior notes

- No balance API exists: the first credit run returning `"credit balance is too low"` marks the credit exhausted (retried after 24 h) and re-runs the same brief on the subscription unless `--no-fallback`.
- With an API key, `claude.ai` connectors are disabled in the child; local MCP servers and ACE hooks still apply (`CREDIT_FIRST_CHILD`, `ACE_DISPATCH_CHILD`).
- `credit_run.py ledger [--days 30]` shows runs and cost per mode (subscription `cost_usd` is only an API-equivalent estimate).
