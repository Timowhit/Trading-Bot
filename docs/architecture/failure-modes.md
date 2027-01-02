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
| The portfolio falls as far as the owner accepts | New buys pause, sales go on, the owner is told once; holds across restarts, settings saves, a recovery and a cleared halt | `test_at_the_limit_the_bot_holds_buys_nothing_and_tells_the_owner_once`, `test_the_pause_survives_a_restart_a_settings_save_and_a_new_strategy`, `test_clearing_a_halt_keeps_the_pause` in `tests/test_fall_limit.py` |
| The pause on new buys can't be saved | That check fails before any order and is tried again | `test_no_buy_when_the_pause_cannot_be_saved` in `tests/test_fall_limit.py` |
| Equity falls past the daily limit | Halt before any other order; stays halted after a restart | `test_daily_loss_limit_halts_before_any_other_order_and_survives_a_restart` |
| Kill switch pressed during a pass | Remaining symbols are not traded | `test_halt_during_a_pass_stops_the_remaining_symbols` |
| Kill switch pressed while the bot waits for an answer it needs for a buy | That buy is not placed, on paper or in a real account | `test_kill_switch_while_the_bot_prepares_a_buy_stops_that_buy`, `test_kill_switch_during_the_last_checks_before_a_real_order_stops_it` in `tests/test_kill_switch_and_crashes.py` |
| Kill switch pressed while a real order is being sent | What filled is booked once, the rest is cancelled | `test_kill_switch_while_a_real_order_is_being_sent_cancels_what_is_left` in `tests/test_kill_switch_and_crashes.py` |
| Kill switch pressed during a restart: at the login check, as the bot starts by itself, or just before the program dies | The halt wins and lasts until Resume | `test_kill_switch_while_the_login_is_checked_after_a_restart`, `test_kill_switch_that_overlaps_an_automatic_start_wins`, `test_a_crash_right_after_the_kill_switch_stays_halted` in `tests/test_kill_switch_and_crashes.py` |
| The halt can't be saved (disk full, settings unreadable) | The bot stays stopped while the program runs, and the owner is told a restart would end the halt | `test_kill_switch_holds_while_the_program_runs_even_if_it_cannot_be_saved`, `test_the_page_shows_a_halt_that_could_not_be_saved` in `tests/test_kill_switch_and_crashes.py` |
| Kill switch pressed while the bot is starting | The halt wins | `test_halt_while_starting_wins` |
| Kill switch pressed while settings are being saved | Both are kept | `test_settings_save_that_overlaps_the_kill_switch_keeps_the_halt` |
| A preset is applied while halted | Still halted | `test_applying_a_strategy_keeps_the_halt` |
| The strategy page is left open, or the market can't be read | No preset is applied or suggested | `test_strategy_page_never_applies_a_preset_by_itself` in `tests/test_presets.py` |
| Robinhood can't be asked about a new symbol | Settings are saved with a warning; a symbol without a price is never traded | `test_symbols_are_saved_with_a_warning_when_robinhood_cannot_be_asked` in `tests/test_symbol_check.py` |
| Two threads change settings at once | Neither change is lost | `test_simultaneous_settings_updates_lose_nothing` |
| Saving settings fails half way | The old file is intact | `test_failed_save_leaves_the_old_settings` |
| The settings file is unreadable | The bot refuses to start; it does not fall back to defaults | `test_unreadable_settings_refuse_to_start` |
| The secrets file is damaged at start | The dashboard refuses to start and says how to recover | `test_damaged_secrets_file_refuses_to_open_the_dashboard` |
| The secrets file is damaged while running | Protected pages stay closed; the file is not overwritten | `test_secrets_file_damaged_while_running_keeps_the_dashboard_closed` |
| Settings become unreadable while running | No new positions | `test_no_new_positions_while_settings_cannot_be_read` in `tests/test_automation.py` |
| The program restarts during the day | The daily loss limit keeps its starting point, and a stock sold by a stop-loss is not bought again | `test_daily_loss_limit_counts_from_the_start_of_the_day_across_restarts`, `test_no_rebuying_after_a_stop_loss_even_after_a_restart` in `tests/test_automation.py` |
| A held stock has no quote | Valued at its last known price, so a loss is not hidden; no new positions | `test_a_missing_quote_does_not_hide_a_loss`, `test_no_new_positions_while_a_held_position_has_no_quote` in `tests/test_automation.py` |
| The bot crashes or keeps failing | It is started again after a growing wait, never over a halt | `test_autopilot_starts_the_bot_after_a_restart_and_a_crash`, `test_autopilot_never_overrides_a_halt` in `tests/test_automation.py` |
| Settings that would break or misdirect the loop | Refused with a message | `test_settings_that_would_break_the_loop_are_refused` |
| Any sequence of paper fills | Cash plus cost of positions equals starting cash plus realized profit | `test_paper_money_reconciles_after_every_fill` |
| The program dies between a trade and its journal entry | Neither is saved; a real fill is booked once at the next look | `test_a_crash_between_the_trade_and_its_record_leaves_neither` in `tests/test_trade_atomicity.py` |
| The database refuses a write during a trade | The whole trade is undone, also in the running bot | `test_a_failed_journal_write_undoes_the_paper_trade`, `test_a_real_fill_that_could_not_be_saved_is_booked_once_on_the_next_look` in `tests/test_trade_atomicity.py` |
| The program dies right after a trade | The day trade and the stop-loss are already saved: no 4th day trade, no buying the stock again that day | `test_a_crash_right_after_a_buy_still_counts_the_day_trade`, `test_a_crash_right_after_a_stop_loss_is_remembered` in `tests/test_automation.py` |
| The program dies right after a buy or a sale | The trade is in the journal once, the money adds up, and it is not repeated | `test_a_crash_right_after_a_trade_keeps_it_once`, `test_a_crash_right_after_a_sale_keeps_it_once` in `tests/test_kill_switch_and_crashes.py` |
| The program dies right after sending a real order | The order is found again, never sent twice | `test_a_crash_right_after_a_real_order_is_sent_never_sends_it_again` in `tests/test_kill_switch_and_crashes.py` |
| The program dies right after sending a real order, and trading is halted or stopped | After the restart the order is found, what filled is booked once and the rest is cancelled. No order is sent, the halt stays, the owner is told | `test_a_halted_restart_cancels_the_order_a_crash_left_open` in `tests/test_kill_switch_and_crashes.py` |
| Cancelling such an order fails, or is accepted but not done | Kept on record and tried again; the owner is told once that it may still fill | `test_a_cancel_that_fails_is_repeated_and_the_owner_is_told_once`, `test_a_cancel_that_is_accepted_but_not_done_yet_is_not_taken_for_done` in `tests/test_kill_switch_and_crashes.py` |
| What happened to such an order can't be learned | Never taken for closed: cancelled anyway if its number is known, looked up again if not | `test_an_order_with_an_unreadable_status_is_cancelled_anyway_but_kept_on_record`, `test_an_order_that_cannot_be_looked_up_stays_on_record_until_it_can` in `tests/test_kill_switch_and_crashes.py` |
| Start is pressed while open orders are being cancelled | Refused for that moment, so no fill is booked twice | `test_open_orders_are_never_handled_twice_at_once` in `tests/test_kill_switch_and_crashes.py` |
| A trade's day-trade or stop-loss record can't be saved | The whole trade is undone and tried again | `test_a_trade_is_undone_when_its_risk_record_cannot_be_saved` in `tests/test_automation.py` |
| Daily prices for comparing stocks can't be loaded | Every stock counts as moving together, so together they stay under `max_similar_pct` (80%); asked again after 10 minutes | `test_bot_treats_stocks_as_similar_when_history_cannot_be_loaded` in `tests/test_investment_limits.py` |
| A stock's daily prices can't be loaded for its page | Position, trades and trigger prices still show; no symbol outside the bot's own is looked up | `test_page_works_without_robinhood`, `test_unknown_symbols_are_not_looked_up` in `tests/test_symbol_page.py` |
| SPY's prices can't be loaded for the Performance page | The rest of the page still loads; saved prices are used, or the page says there are none | `test_saved_prices_are_used_while_robinhood_is_unreachable`, `test_page_data` in `tests/test_performance_page.py` |
| A paper day can't be saved for the comparison with a backtest | Logged; the daily decision stands and is not repeated; the day doesn't count | `test_a_day_that_cannot_be_saved_does_not_repeat_the_decision` in `tests/test_paper_check.py` |
| Closing prices for the paper comparison are missing | It says so and claims no match | `test_nothing_is_claimed_without_a_run_or_prices` in `tests/test_paper_check.py` |
| A closing price for the strategies side by side is missing | That day waits and the page names it; a saved result is never shortened | `test_a_missing_close_holds_the_day_back`, `test_missing_prices_never_shorten_a_result` in `tests/test_comparison.py` |
| The strategies side by side can't be calculated or saved | Logged and tried again; the strategy tests go on | `test_a_failure_is_tried_again_and_does_not_stop_the_strategy_tests` in `tests/test_comparison.py` |
| Fractional shares are on when a real account is chosen, or a fraction reaches a real order | Refused; nothing is sent | `test_a_real_account_refuses_it`, `test_a_real_buy_of_a_fraction_is_never_sent` in `tests/test_fractional_shares.py` |
| The activity record can't be written | A halt still holds and is still announced; a settings change is kept | `test_a_halt_holds_and_is_announced_when_it_cannot_be_recorded`, `test_a_settings_change_is_kept_when_it_cannot_be_recorded` in `tests/test_activity.py` |
| Resetting the paper portfolio fails half way | The old portfolio and its history stay | `test_a_failed_paper_reset_keeps_the_old_portfolio_and_its_history` in `tests/test_trade_atomicity.py` |
| Clocks change | The market still opens at 9:30 Eastern | `test_market_opens_at_930_eastern_on_both_sides_of_a_clock_change` |
| The saved login has expired | The bot does not start and says why | `test_login_failure_stops_with_error` in `tests/test_bot_runner.py` |
| The login is about to end | A warning on the dashboard and one message a day for 3 days, also across restarts | `test_reminder_once_a_day_in_the_last_days` in `tests/test_login_life.py` |
| Renewing a working login fails or is not approved | The old login is used again | `test_a_failed_renewal_goes_back_to_the_old_login` in `tests/test_login_life.py` |
| One of two saved logins has expired | The other is tried after a restart | `test_redeploy_tries_every_saved_session` in `tests/test_saved_session.py` |
| The hosted program is killed | Everything it printed is already in the host's log | `test_program_serves_with_the_production_server` in `tests/test_server.py` |
| The log file can't be written, or the disk is full | The bot carries on; the console still has every message | `test_a_folder_that_cannot_be_written_only_warns`, `test_a_full_disk_does_not_stop_the_caller` in `tests/test_logs.py` |
| Another program has the log file open when it is full (Windows) | Writing goes on in the same file; older parts are kept | `test_file_held_open_by_another_program_loses_nothing` in `tests/test_logs.py` |
| An error message quotes a login, token or account number | It is hidden in the log | `test_secrets_are_hidden`, `test_a_traceback_hides_secrets_too` in `tests/test_logs.py` |
| A second copy of the program is started | It exits before its bot can trade | `test_second_copy_exits_before_its_bot_starts` in `tests/test_server.py` |
| An automatic strategy test fails | Reported and retried later; settings unchanged | `test_failure_is_reported_and_retried_later` in `tests/test_autotest.py` |
| A style that counts days is combined with intraday checks (a settings file edited by hand) | It still decides once a day, near the close; saving that combination is refused | `test_buy_hold_buys_once_a_day_at_most_and_never_without_a_price` in `tests/test_swing.py`, `test_validation_rejects` in `tests/test_strategies.py` |
| A mid-term or long-term style has too little price history | It waits; nothing is bought | `test_long_styles_wait_for_enough_history` in `tests/test_swing.py` |
| Robinhood is down or logged out while stocks are being suggested | Stops after 3 failures in a row and says so; settings unchanged; it can be tried again | `test_an_outage_is_not_waited_for_once_per_symbol_and_can_be_retried`, `test_lost_login_is_reported_without_asking_for_prices` in `tests/test_suggestions.py` |
| Robinhood can't confirm that a stock suggested on Home can be traded | It is not added; the owner is told to try later | `test_one_robinhood_does_not_confirm_is_not_added` in `tests/test_stock_ideas.py` |
| A notification channel fails | Logged; other channels and the loop carry on | `test_failing_channel_is_logged_and_others_still_send` in `tests/test_notify.py` |
| A test tries to reach a real service | The test fails | `test_tests_cannot_reach_a_real_service` |

## Known gaps

Not covered by a test. Do not describe these as safe.

| Gap | Consequence |
|---|---|
| Swing mode checks exits only at the daily decision | A fall during the day is not acted on until then |
| The bot is started on paper while a real order it could not cancel is still open | That order is looked at again only when the bot stops; until then it can fill |
| While Robinhood can't be reached, an open real order can't be cancelled | It can fill until the end of the day. The owner is told to check the Robinhood app |
| Shares disappear without a sale while the bot's own sale of that stock is open | They look like that sale filling, so another stock can be bought until the order is settled, about a minute |

## Real orders

Tested only against a simulated Robinhood. Each case and its safe behavior is in [automated-trading.md](automated-trading.md), with tests in `tests/test_execution.py` and `tests/test_rh_agent.py`: lost reply, partial fill, refusal, an order still open when the bot stops, a restart with open orders, and an order that cannot be checked.

Holdings that differ from Robinhood's, or can't be read, stop buying (`test_after_a_restart_missing_shares_stop_every_new_position`, `test_nothing_is_bought_while_holdings_cannot_be_read`).

| What breaks | Safe behavior | Test in `tests/test_execution.py` |
|---|---|---|
| The owner sells all or part of the bot's shares by hand | Booked once at the real price; buying resumes; sales use the shares that are left | `test_shares_sold_by_hand_are_booked_at_their_real_price_and_buying_resumes`, `test_a_sale_by_hand_while_the_bot_was_off_is_booked_after_the_restart` |
| The list of holdings is out of date | Nothing is booked, and nothing is bought while it differs from the bot's records | `test_a_stale_holdings_list_changes_nothing` |
| Holdings or orders can't be read | Nothing is booked or bought; asked again at the next check | `test_a_failed_read_books_nothing_and_is_repeated` |
| Shares are missing and no sale explains all of them | The records stay as they are; no new positions (CLD-028) | `test_missing_shares_without_a_matching_sale_are_not_guessed_at` |
| The bot sells a stock whose shares are already missing | The open sale doesn't hide the gap, also after a restart: nothing is bought | `test_selling_the_rest_does_not_hide_missing_shares`, `test_live_bot_buys_nothing_while_shares_are_missing_without_a_sale` in `tests/test_automation.py` |
| The database refuses the correction | None of it is saved; booked once at the next check | `test_a_hand_sale_that_cannot_be_saved_is_booked_once_later` |
