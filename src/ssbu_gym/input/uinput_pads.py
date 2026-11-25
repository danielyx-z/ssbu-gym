"""Two real (uinput) game controllers, one per player.

The game binds a fighter to a controller that *joined* through its normal pad
layer; the synthetic pads block does not do that for player 2.  Two uinput
Xbox-style devices do: the game sees two ordinary pads, player 1's first.

Same interface as :class:`~ssbu_gym.input.pads_block.PadsBlock` (``set``,
``neutral``, ``write``, ``close``) so :class:`~ssbu_gym.duel.Duel` can drive
either.  Needs write access to ``/dev/uinput``.
"""
from __future__ import annotations

from ssbu_gym.input.gym_input import VirtualPad

NAMES = ("SSBU Virtual Pad", "SSBU Virtual Pad 2")
#: PadsBlock (XInput) button names -> the uinput names
_RENAME = {"LEFT": "DPAD_LEFT", "RIGHT": "DPAD_RIGHT", "UP": "DPAD_UP", "DOWN": "DPAD_DOWN"}


class UinputPads:
    def __init__(self, players: int = 2):
        self.players = int(players)
        self.pads: list = [None] * self.players
        self._state = [self._empty() for _ in range(self.players)]

    @staticmethod
    def _empty() -> dict:
        return {"buttons": (), "stick": (0.0, 0.0), "cstick": (0.0, 0.0),
                "trigger": 0.0, "connected": True}

    def create(self, player: int):
        """Create one player's device.  Create player 1's first and wait until the
        game has joined it before creating player 2's."""
        if self.pads[player] is None:
            pad = VirtualPad(name=NAMES[player], lock=(player == 0))
            self.pads[player] = pad.create()
            pad.apply({})
        return self.pads[player]

    def open(self) -> "UinputPads":
        return self

    def set(self, player: int, buttons=(), stick=(0.0, 0.0), cstick=(0.0, 0.0),
            trigger: float = 0.0, connected: bool = True) -> None:
        if not 0 <= int(player) < self.players:
            raise ValueError(f"player must be 0..{self.players - 1}")
        names = [_RENAME.get(str(b).upper(), str(b).upper()) for b in (buttons or ())]
        self._state[player] = {"buttons": tuple(names), "stick": tuple(stick),
                               "cstick": tuple(cstick), "trigger": float(trigger),
                               "connected": bool(connected)}

    def neutral(self, player: int, connected: bool = True) -> None:
        self.set(player, connected=connected)

    def write(self) -> None:
        for i, pad in enumerate(self.pads):
            if pad is None:
                continue
            st = self._state[i]
            pad.apply({"buttons": st["buttons"], "stick": st["stick"],
                       "cstick": st["cstick"], "trigger": st["trigger"]})

    def close(self) -> None:
        for i, pad in enumerate(self.pads):
            if pad is not None:
                try:
                    pad.destroy()
                except Exception:                      # noqa: BLE001
                    pass
                self.pads[i] = None
