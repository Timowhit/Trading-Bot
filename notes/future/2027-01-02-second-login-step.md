# Plan: a second login step

Plan for CLD-043, 2027-01-02. **PROPOSED. Nothing is built until the owner approves it (SHR-012).**

## Why

One password protects a page that can trade a real account. If it leaks or is guessed, nothing else stands in the way. Today five wrong tries from one address block that address for 15 minutes, which does not help against a stolen password.

## Recommended way: a code from an authenticator app

After the password, the page asks for the 6-digit code from an app such as Google Authenticator, 1Password or Apple Passwords.

| | A. Authenticator app (recommended) | B. Passkey (fingerprint or face) |
| --- | --- | --- |
| Stops a stolen or guessed password | Yes | Yes |
| Stops a fake login page | No | Yes |
| New dependency | None: Python has what it needs | A WebAuthn library |
| Works on any device and address | Yes | Tied to one web address, so the hosted and local pages need separate ones |
| Work | Small | Medium |

B is stronger ([NIST](https://pages.nist.gov/800-63-4/sp800-63b.html) does not count typed codes as safe against fake pages). A closes the larger gap now, and B can be added later.

## How it would work

- **Off until the owner sets it up** in Settings. Setting up needs the password again, shows a key to add to the app, and turns on only after a correct code. So nobody is locked out by a failed setup.
- **On a phone** the key is a link that opens the app. On a computer it is typed over. A picture to scan would need a small extra library, so it is left out.
- **Every login** asks for the code. A login lasts 24 hours, as now.
- **Switching to the real account** asks for a new code, also when already logged in.
- **The kill switch never asks for one** once logged in. Stopping must stay fast.
- **Turning it on or off, or changing the password,** ends every other login.

## If the phone is lost

1. **Ten recovery codes,** shown once during setup. Each works once. Keep them on paper or in a password manager.
2. **Without those:** set `RESET_SECOND_STEP` to `1` on Render and redeploy, or remove the entry from `.bot_secrets.json` on your own computer. Only someone with access to the host can do that, and they could change the password there already. The page shows a warning until the variable is removed.

## Safety rules for the code

| Risk | Rule |
| --- | --- |
| Guessing | Five wrong codes in 15 minutes block the second step for everyone, and the owner is notified. Only someone who knows the password gets that far |
| Using a seen code again | Each code works once; the last one used is saved |
| Clocks that differ | The previous 30-second code is accepted too, no wider |
| The key leaks | Kept in `.bot_secrets.json` with the other secrets, never in logs, settings or the browser after setup |
| The secrets file can't be read | The page does not open, as today. It never falls back to the password alone |
| The bot | Keeps running. Login has no effect on trading |

These follow the [OWASP guidance](https://cheatsheetseries.owasp.org/cheatsheets/Multifactor_Authentication_Cheat_Sheet.html) and RFC 6238.

## Building it

1. The code check and recovery codes, tested with the published RFC 6238 examples.
2. Login, setup and recovery, with tests for replay, guessing, a damaged secrets file and every route while only the password is given.
3. The pages, on a phone and a computer, in both themes.

One pull request, off until set up. It does not touch the bot, its settings or the paper run.

## Decision for the owner

Approve way A. **Recommended, and worth having before real-account trading (ENG-006).**
