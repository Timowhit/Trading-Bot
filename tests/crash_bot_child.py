"""
Run by test_kill_switch_and_crashes.py in a process of its own: runs the whole bot until a chosen
moment, then dies there without any cleanup, as a power cut or a killed server would. Real orders
go to a simulated Robinhood, whose orders are written to a file: it outlives the bot.

Usage: python crash_bot_child.py FOLDER MODE MOMENT
    MOMENT: 'trade saved', 'sale saved', 'order sent' (the reply never arrives; LIVE only) or 'halted'
"""

import json
import os
import sys
from pathlib import Path

from test_automation import Bot

CRASHED = 42  # exit code: died at the chosen moment, not by accident
ORDERS_FILE = 'orders_at_robinhood.json'


def main(folder, mode, moment):
    folder = Path(folder)
    b = Bot(folder, trading_mode=mode.lower(), automation_enabled=True, max_daily_loss_pct=0.5)
    if mode == 'LIVE':
        b.runner.live.set_allocation(1_000)
    fills = [b.rh.fill] if mode == 'LIVE' else []

    def die():
        (folder / ORDERS_FILE).write_text(json.dumps(b.rh.placed))
        os._exit(CRASHED)

    def die_once_told_of(side):
        """The owner is told right after a trade is saved."""

        def notify(event, title, text, priority='default'):
            if event == 'trade' and b.trades()[-1][1] == side:
                die()

        b.runner.notifier.notify = notify

    if moment == 'trade saved':
        die_once_told_of('BUY')
    elif moment == 'sale saved':
        die_once_told_of('SELL')
    elif moment == 'order sent':
        place = b.rh.place

        def place_and_die(*args):
            place(*args)
            die()

        b.rh.place = place_and_die
    elif moment == 'halted':

        def halt_and_die():
            b.runner.halt('Kill switch pressed')
            die()

        b.play(100, 100, 100, halt_and_die)
    b.play(100, 100, 100, 95, *fills, 95, 110, *fills, 110)


if __name__ == '__main__':
    main(*sys.argv[1:])
