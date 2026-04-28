# UI Test Report

Generated: 2026-04-27 15:04:00 EDT

**Summary:** 53 pass / 0 fail / 0 skip — 53 total

## Probes

| Phase | Probe | Status | Notes |
|-------|-------|--------|-------|
| 1.4 | GET /login renders | PASS | status=200 |
| 1.5 | unauth /admin redirects to /login | PASS |  |
| 1.6 | unauth API returns 401 not 302 | PASS |  |
| 1.1 | GET / | PASS | status=200 |
| 1.3a | GET /catalog | PASS | status=200 |
| 1.3b | GET /features | PASS | status=200 |
| 2.6 | wrong password rejected | PASS | status=200 |
| 2.6b | no user enumeration | PASS |  |
| 2.5 | valid login | PASS |  |
| 2.5b | authed dashboard 200 | PASS | status=200 |
| 2.9 | CSRF-less POST rejected | PASS | status=400 |
| 3.e | post-init /setup redirects | PASS | status=302 |
| 3.f | /setup/status responds | PASS | status=200 |
| 4.1 | add instrument valid | PASS |  |
| 4.2 | duplicate UUID rejected | PASS | still 1 row (no flash visible) |
| 4.3 | invalid UUID rejected | PASS |  |
| 4.6 | PDF disguised as JPG rejected | PASS |  |
| 4.7 | 413 on oversized upload | PASS |  |
| 4.4 | notes truncated to 1000 | PASS | persisted len=1000 |
| 4.9 | delete instrument | PASS |  |
| 4.11 | concurrent save-notes serialized | PASS | all 200, survivor='thread-7-XXXXXXXXXXXXXXXXXXXXX' |
| 5.2-source | renewal grad_year fallback present in source | PASS |  |
| 6.1 | manual checkout | PASS |  |
| 6.3 | single check-in clears student fields | PASS |  |
| 6.2 | double-checkout blocked w/o override | PASS | student name unchanged |
| 7.0 | GET /admin/settings | PASS |  |
| 7.0b | settings form has fields | PASS | count=50 |
| 7.2a | STUDENT_CHECKOUT_FORM_URL persists | PASS |  |
| 7.2b | URL re-renders after save | PASS |  |
| 7.2c | URL clears to empty | PASS |  |
| 7.4 | config file py-compiles | PASS |  |
| 7.5.admin_notification | test-email endpoint responds | PASS |  |
| 7.5.checkout_approved | test-email endpoint responds | PASS |  |
| 7.5.renewal_rejection | test-email endpoint responds | PASS |  |
| 8.1 | 404 returns real 404 | PASS |  |
| 8.3 | CSRF failure → 400/403 | PASS | status=400 |
| 9.4 | broken SMTP config still compiles | PASS | live SMTP outage requires app restart — covered by 7.5 endpoint |
| 9.x | config restored after outage tests | PASS |  |
| 10.2 | background timers: single owner under multi-proc boot | PASS | no extra worker grabbed the lock — held by main app |
| 11.1 | settings injection blocked | PASS |  |
| 11.1b | config compiles after injection attempt | PASS |  |
| 11.2 | edit nonexistent UUID handled | PASS | status=302 |
| 11.3 | delete nonexistent UUID handled | PASS | status=302 |
| 11.4 | empty add rejected | PASS |  |
| 11.5 | notes with newlines/commas/quotes round-trip | PASS |  |
| 11.6 | .txt upload rejected | PASS |  |
| 11.7a | /api/storage-info | PASS | status=503 |
| 11.7b | /api/instrument-metrics/<bad> | PASS | status=200 |
| 11.8 | logout invalidates API session | PASS |  |
| 11.9 | audit log contains entries | PASS | size=12854 |
| 12.6 | image-serve path traversal blocked | PASS | status=403 |
| 12.1 | dashboard-stats authed JSON | PASS | data={"available": 2, "checked_out": 1, "pending_requests": 0, "total": 3} |
| 12.2 | instruments page renders | PASS | status=200 elapsed=0.00s |
