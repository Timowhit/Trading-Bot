# Failure modes

What must happen when something breaks. A change that touches a row keeps its test passing; a new way to fail gets a new row and a test. The `/failure-testing` skill is the procedure.

**Safe** means: no order based on bad data, a halt stays in force, money adds up, and the owner can find out.

## Covered

Tests are in `tests/test_failure_modes.py` unless named.

| What breaks | Safe behavior | Test |
|---|---|---|
| Robinhood is down or raises during a pass | No order that pass; one notification; trading resumes when it answers | `test_broker_outage_places_no_order_tells_the_owner_and_recovers` |
| A quote is missing for a stock we hold | Not treated as a fall to $0: no stop-loss, no halt | `test_missing_price_never_trades_a_held_position` |
| A quote is blank, text, NaN, infinite or negative | Becomes "no price" | `test_broker_turns_unusable_quotes_into_no_price` |
| One symbol causes an error | The other symbols still trade | `test_one_broken_symbol_does_not_stop_the_others` |
| Equity falls past the daily limit | Halt before any other order; stays halted after a restart | `test_daily_loss_limit_halts_before_any_other_order_and_survives_a_restart` |
| Kill switch pressed during a pass | Remaining symbols are not traded | `test_halt_during_a_pass_stops_the_remaining_symbols` |
| Kill switch pressed while the bot is starting | The halt wins | `test_halt_while_starting_wins` |
| Kill switch pressed while settings are being saved | Both are kept | `test_settings_save_that_overlaps_the_kill_switch_keeps_the_halt` |
| A preset is applied while halted | Still halted | `test_applying_a_strategy_keeps_the_halt` |
| Two threads change settings at once | Neither change is lost | `test_simultaneous_settings_updates_lose_nothing` |
| Saving settings fails half way | The old file is intact | `test_failed_save_leaves_the_old_settings` |
| The settings file is unreadable | The bot refuses to start; it does not fall back to defaults | `test_unreadable_settings_refuse_to_start` |
| The secrets file is damaged at start | The dashboard refuses to start and says how to recover | `test_damaged_secrets_file_refuses_to_open_the_dashboard` |
| The secrets file is damaged while running | Protected pages stay closed; the file is not overwritten | `test_secrets_file_damaged_while_running_keeps_the_dashboard_closed` |
| Settings that would break or misdirect the loop | Refused with a message | `test_settings_that_would_break_the_loop_are_refused` |
| Any sequence of paper fills | Cash plus cost of positions equals starting cash plus realized profit | `test_paper_money_reconciles_after_every_fill` |
| Clocks change | The market still opens at 9:30 Eastern | `test_market_opens_at_930_eastern_on_both_sides_of_a_clock_change` |
| The saved login has expired | The bot does not start and says why | `test_login_failure_stops_with_error` in `tests/test_bot_runner.py` |
| A second copy of the program is started | It exits before its bot can trade | `test_second_copy_exits_before_its_bot_starts` in `tests/test_server.py` |
| An automatic strategy test fails | Reported and retried later; settings unchanged | `test_failure_is_reported_and_retried_later` in `tests/test_autotest.py` |
| A notification channel fails | Logged; other channels and the loop carry on | `test_failing_channel_is_logged_and_others_still_send` in `tests/test_notify.py` |
| A test tries to reach a real service | The test fails | `test_tests_cannot_reach_a_real_service` |

## Known gaps

Read in the code, not covered by a test. Do not describe these as safe.

| Gap | Consequence |
|---|---|
| The day's starting equity for the loss limit is only in memory | A restart during the day sets a new baseline, so the bot can lose more than the limit in one day |
| The "no re-entry after a stop-loss" block is only in memory | A restart can buy the same falling stock again that day |
| The paper portfolio is saved before the journal row | A crash or database error between the two leaves a position with no trade in the journal |
| When a quote is missing, equity uses the position's average cost | The daily loss check can miss a real fall, or see one that did not happen |
| Swing mode checks exits only at the daily decision | A fall during the day is not acted on until then |

## Before live trading

Real orders add failures paper trading cannot have. Each needs a row and a test first: an order sent but its answer lost; a partial fill; a rejected order; an order still open at the close or when the kill switch is pressed; the same order sent twice; positions changed outside the bot; buying power different from the bot's record.
