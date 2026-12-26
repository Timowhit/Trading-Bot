"""
What the bot must remember for the rest of the trading day, saved so that a restart
doesn't reset it: the daily loss limit's starting point, symbols sold by a
stop-loss or by the owner, and whether the daily swing decision has been made. Paper and
live are kept apart.

Nothing is kept in memory: when a trade is undone, what was saved with it is undone as well.
"""

import datetime as dt


class DayState:
    def __init__(self, store, mode):
        self.store = store
        self.key = f'day:{mode}'

    def _load(self):
        return self.store.get_json(self.key) or {}

    @property
    def date(self):
        day = self._load().get('date')
        return dt.date.fromisoformat(day) if day else None

    @property
    def start_equity(self):
        return self._load().get('start_equity')

    def _on(self, day):
        """The state for `day`, fresh if the saved one is from another day."""
        state = self._load()
        return state if state.get('date') == day.isoformat() else {'date': day.isoformat()}

    def _save(self, state):
        self.store.set_json(self.key, state)

    def save_equity(self, day, start_equity):
        state = self._on(day)
        if state.get('start_equity') != start_equity:
            self._save({**state, 'start_equity': start_equity})

    def forget_equity(self):
        state = self._load()
        state.pop('start_equity', None)
        self._save(state)

    def was_stopped_out(self, symbol, day):
        return symbol in self._on(day).get('stopped_out', [])

    def add_stopped_out(self, symbol, day):
        state = self._on(day)
        self._save({**state, 'stopped_out': [*state.get('stopped_out', []), symbol]})

    def swing_decided(self, day):
        return bool(self._on(day).get('swing_decided'))

    def set_swing_decided(self, day):
        self._save({**self._on(day), 'swing_decided': True})
