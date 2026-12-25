---
name: security-audit
description: Use when asked to review the trading bot's security, or a branch or feature for vulnerabilities - login, brokerage credentials and sessions, route access, cross-site requests, script injection, secrets in logs or git, and anything that could trigger or unblock trades. Evidence-based; never destructive.
argument-hint: '[scope: whole app, a route, a PR or branch]'
---

# Security audit

Scope: $ARGUMENTS (default: this branch's diff against `Stock_market`; say which scope you chose).

Read code and run local tests only. Never test the deployed app or a real account. A finding needs evidence; an idea without evidence is a concern, not a vulnerability.

What an attacker wants here: the Robinhood session, the ability to trade or lift a halt, and the owner's financial data.

## 1. Map the attack surface

Routes in `tradingbot/web/`, with the public list in `tests/test_route_access.py`. Read `docs/architecture/web-and-security.md`.

## 2. Check each area

| Area | What to verify, with the file that proves it |
|---|---|
| Access | `@require_auth` on every route that shows or changes anything; first-run routes closed once set up and in the cloud |
| Login | Salted hash, constant-time compare, rate limit, cookie flags, stable session key |
| Trading controls | Start, stop, resume, reset, mode and settings: POST, signed in, same site; halt and mode cannot be set through `/api/settings` or a preset |
| Credentials and session | Owner-only files; line breaks refused in `.env` values; nothing in settings, responses or logs; the saved session is unpickled only from the owner's own files |
| Injection | `?` parameters in SQL; escaped values in templates and `innerHTML`; formula-safe CSV |
| Browser policy | Strict CSP on every answer, no inline code, `frame-ancestors 'none'` |
| Outbound requests | Notification addresses come from the environment, `https` only; tokens never logged |
| Errors | Plain sentences to the browser, detail in the server log |
| Exposure | Local mode listens on this computer only; the service worker does not cache API answers |
| Supply chain | Pinned versions, `pip-audit`, gitleaks, workflow permissions |

## 3. Prove or dismiss

Confirm with a failing local test or a request sequence against a throwaway instance. If you cannot, keep it as a concern and say what would confirm it.

## 4. Report

```
Title
Severity: Critical | High | Medium | Low | Informational   Status: Confirmed | Concern
Location: file:line and route
Evidence: code, test or request and response
Impact: who can do what
Fix: smallest change, and the regression test to add
```

Trading without the owner, a stolen brokerage session or a login bypass is Critical. Record confirmed issues in `notes/tester_findings.md`. The repository is public: tell the owner about a Critical or High issue privately before writing exploit details into it.
