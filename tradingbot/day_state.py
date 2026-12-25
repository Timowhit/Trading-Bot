"""
What the bot must remember for the rest of the trading day, saved so that a restart
doesn't reset it: the daily loss limit's starting point, symbols sold by a stop-loss,
and whether the daily swing decision has been made. Paper and live are kept apart.
"""

import datetime as dt


class DayState:
    def __init__(self, store, mode):
        self.store = store
        self.key = f'day:{mode}'
        self._state = store.get_json(self.key) or {}

    @property
    def date(self):
        day = self._state.get('date')
        return dt.date.fromisoformat(day) if day else None

    @property
    def start_equity(self):
        return self._state.get('start_equity')

    def _on(self, day):
        """The state for `day`, fresh if the saved one is from another day."""
        if self._state.get('date') != day.isoformat():
            self._state = {'date': day.isoformat()}
        return self._state

    def _save(self):
        self.store.set_json(self.key, self._state)

    def save_equity(self, day, start_equity):
        if self._on(day).get('start_equity') != start_equity:
            self._state['start_equity'] = start_equity
            self._save()

    def forget_equity(self):
        self._state.pop('start_equity', None)
        self._save()

    def was_stopped_out(self, symbol, day):
        return self.date == day and symbol in self._state.get('stopped_out', [])

    def add_stopped_out(self, symbol, day):
        self._on(day).setdefault('stopped_out', []).append(symbol)
        self._save()

    def swing_decided(self, day):
        return self.date == day and bool(self._state.get('swing_decided'))

    def set_swing_decided(self, day):
        self._on(day)['swing_decided'] = True
        self._save()
