# Security

This tool feeds untrusted repository content to a model and then runs the code the
model writes.

## Controls

| Threat | Control |
|---|---|
| Generated or malicious code | Disposable container: no network, non-root, all capabilities dropped, `no-new-privileges`, read-only root, memory/CPU/PID limits, timeout |
| Secret theft | No environment variables forwarded; `.git` and `.env*` are not copied into the sandbox; secret-looking files are never indexed or editable |
| Prompt injection | Repository, web and test output are delimited with random tags and declared untrusted; model output can only produce validated edits; publishing needs a human |
| Path escape | Edits reject absolute paths, `..`, symlinks, `.git`, `.github` |
| Gaming the tests | Existing tests and test configuration cannot be modified; generated tests go to the reviewer and are visible in the diff |
| Command injection via git | Only `https://github.com/<owner>/<repo>` URLs; no shell; hooks disabled |
| Token leakage | Token passed to git through the environment, not arguments or URLs |
| Cross-site requests, DNS rebinding | Origin check, trusted-host list, optional API key; dashboard renders text only |
| Publishing something unreviewed | Approval is atomic and verifies the diff still matches |

## What this does not protect against

- Prompt injection can still produce a harmful but plausible patch. **Read the diff.**
- A container shares the host kernel. Use a VM for hostile repositories.
- `SANDBOX_INSTALL_DEPS=true` runs third-party install scripts **with network
  access**. It is off by default.
- Code under test can print fake test summaries or exit early.
- The sandbox does not limit how much disk a test run can fill before its timeout.
- Code, diffs and test output are sent to your LLM provider.
- Do not expose the server to a network: it has no user accounts.
