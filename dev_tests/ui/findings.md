# UI Test Findings (2026-04-27)

End-to-end UI test pass against an isolated copy of the app on port 5002.
53 HTTP probes across login, signup, instrument CRUD, manual checkout/check-in,
admin settings round-trip, error handlers, integration outage simulation,
background timers, and adversarial inputs.

**Final state:** 53 / 0 / 0 (all green) after fixing two real defects below.

---

## Defects discovered and fixed

### #1 — Fresh-install crash from broken relative import (high)

**File:** [config_example/__init__.py](../../config_example/__init__.py)

The example package shipped `from ..config import *`, which depends on
`config_example` being a sub-package of an outer package. When `app.py:_bootstrap_config`
copies `config_example/` → `config/` on first run (the documented setup path),
the file becomes `config/__init__.py` with the same broken import — there is
no parent package to relative-import from. `app.py` then crashes with the
generic message *"ERROR: config/ could not be created. Check that
config_example/ exists."*, which misleads the operator into thinking
`config_example/` is missing when in fact it's the import that's wrong.

**Fix:** changed to `from .config import *` (sibling-relative). Verified by
running a fresh-install simulation: copy `config_example/` to `config/` in a
clean dir, then `from config import SECRET_KEY` succeeds.

**Impact:** every new deployment was hitting this until an operator manually
edited `config/__init__.py`. Probably masked because most installs predate the
bug or had `config/` checked in already.

---

### #2 — Admin settings save can corrupt the active config file (high)

**Files:**
[app/routes/admin.py](../../app/routes/admin.py) (settings POST handler, lines 312-333)
[app/services/config_writer.py](../../app/services/config_writer.py) (`_replace_value`, used by setup wizard + admin)

When persisting a setting, both code paths used the pattern:

```python
re.sub(pattern, f'{key} = {repr(value)}', content, flags=re.MULTILINE)
```

`re.sub` interprets backslash sequences (`\n`, `\g<1>`, `\1`, etc.) in the
replacement string. `repr()` of a string containing a real newline produces a
literal backslash + n. `re.sub` then re-converts that into a real newline,
splitting the assignment across multiple lines and breaking the file's syntax
the next time anything runs `from config import *`.

Reproducible attack: an admin pastes a multi-line URL (or *any* value with an
embedded newline) into the *Student Checkout Form URL* field and clicks Save.
The next page load — and every restart after — fails with
`SyntaxError: unterminated string literal`. The app is bricked until an
operator hand-edits the corrupt file. No code execution (Python's `repr` does
escape quotes), but trivial DoS from any admin or anyone who tricks an admin
into a malformed paste.

**Fix:** swap the string replacement for a **callable** replacement
(`lambda m, t=new_token: m.group(1) + t`), which suppresses backslash
interpretation. Same change applied to both call sites.

**Regression test:** [dev_tests/test_09_settings_regex_safety.py](../test_09_settings_regex_safety.py)
covers embedded newlines, regex backreferences (`\g<1>`), apostrophes, ints,
bools, and missing-key append. All seven tests pass.

---

## Areas tested clean

| Area | Probes |
|------|--------|
| Public landing / catalog / features routing | 1.1, 1.3a, 1.3b |
| Auth: login, logout, wrong password, unknown email, no user enumeration | 2.5–2.8, 2.6b |
| CSRF enforcement (form + AJAX) | 2.9, 8.3 |
| API redirect behavior — 401 not 302 | 1.6, 11.8 |
| Setup wizard guards post-init | 3.e, 3.f |
| Instrument CRUD (add/edit/delete, dup UUID, XSS UUID, MIME-spoofed PDF, oversized 413) | 4.1–4.9 |
| Notes max-length truncation, CSV escaping (newlines/commas/quotes) | 4.4, 11.5 |
| Concurrent save-notes serialization (8-thread hammer) | 4.11 |
| Manual checkout / single check-in / double-checkout block | 6.1–6.3 |
| Settings round-trip (URL set → re-render → clear) on the recently-wired form-URL fields | 7.2a-c |
| Settings save preserves config compilability under crafted payload | 7.4, 11.1, 11.1b |
| Test-email endpoints respond gracefully when EMAIL_ENABLED=False | 7.5.* |
| 404 returns real status 404 (not the old redirect) | 8.1 |
| 413 fires for oversized uploads | 4.7 |
| Reversible SMTP outage config edit compiles | 9.4 |
| Background timers — single-owner under simultaneous worker imports | 10.2 |
| Edit/delete nonexistent UUID handled (no 500) | 11.2, 11.3 |
| Empty form submission rejected (no phantom row) | 11.4 |
| `.txt` upload rejected | 11.6 |
| `/api/storage-info` returns 503 when feature disabled | 11.7a |
| Logout invalidates API session | 11.8 |
| Audit log written for CRUD operations | 11.9 |
| Image-serve path traversal blocked | 12.6 |
| Dashboard stats JSON shape correct | 12.1 |
| Instruments page renders | 12.2 |

---

## Areas not covered (deliberate)

- **Playwright visual journeys.** HTTP coverage is comprehensive; client-side
  JS bugs and CSS regressions are out of scope for this pass. If we want a
  visual check, install Playwright + Chromium and run a small set of journeys
  separately.
- **Live SMTP outage end-to-end.** The harness only verifies the broken
  config compiles; an actual send-with-blackhole-host probe requires a fresh
  app boot and was deferred.
- **Sheets / Drive integration paths.** Disabled in test config to keep boot
  hermetic. The architecture review already covered these statically.
- **Setup wizard end-to-end.** We test the post-init guard only; running each
  of the 5 wizard steps with a fresh `data_test/` is mechanical and unlikely
  to regress (already covered by the existing config_writer tests).

---

## How to re-run

```
.venv/bin/python dev_tests/ui/harness.py
```

The harness wipes and re-stages `/tmp/iat_ui_test/`, boots the app on port
5002, runs all probes, and writes a fresh `dev_tests/ui/ui_test_report.md`.
Total runtime ~30 seconds. Restores all config files before exiting; leaves
the test admin account only in the throwaway `/tmp/iat_ui_test/data/`.
