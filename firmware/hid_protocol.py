"""Shared, bounded USB input vocabulary; no text, paths or shell commands."""
BUTTONS = {'left': 1, 'right': 2, 'middle': 4, 'back': 8, 'forward': 16}
KEYS = {chr(97 + i): 4 + i for i in range(26)}
KEYS.update({str(i): 29 + i for i in range(1, 10)})
KEYS.update({'0': 39, 'enter': 40, 'esc': 41, 'backspace': 42, 'tab': 43, 'space': 44,
             '-': 45, '=': 46, '[': 47, ']': 48, '\\': 49, ';': 51, "'": 52,
             '`': 53, ',': 54, '.': 55, '/': 56, 'capslock': 57,
             'printscreen': 70, 'scrolllock': 71, 'pause': 72, 'insert': 73,
             'home': 74, 'pageup': 75, 'delete': 76, 'end': 77, 'pagedown': 78,
             'right': 79, 'left': 80, 'down': 81, 'up': 82, 'numlock': 83,
             'kp_divide': 84, 'kp_multiply': 85, 'kp_subtract': 86, 'kp_add': 87,
             'kp_enter': 88, 'kp_0': 98, 'kp_decimal': 99, 'menu': 101})
KEYS.update({f'f{i}': 57 + i for i in range(1, 13)})
KEYS.update({f'kp_{i}': 88 + i for i in range(1, 10)})
MODIFIERS = {'ctrl': 1, 'shift': 2, 'alt': 4, 'win': 8,
             'rightctrl': 16, 'rightshift': 32, 'rightalt': 64, 'rightwin': 128}


def keyboard_packet(keys):
    if not isinstance(keys, list) or not 1 <= len(keys) <= 14 or any(type(k) is not str for k in keys):
        raise ValueError('Expected a list of keyboard keys')
    if len(set(keys)) != len(keys) or any(k not in KEYS and k not in MODIFIERS for k in keys):
        raise ValueError('Unknown or repeated keyboard key')
    ordinary = [KEYS[k] for k in keys if k in KEYS]
    if len(ordinary) > 6:
        raise ValueError('Boot keyboard allows at most six ordinary keys')
    return bytes([sum(MODIFIERS[k] for k in keys if k in MODIFIERS), 0, *ordinary, *([0] * (6 - len(ordinary)))])


def validate(action):
    if not isinstance(action, dict) or type(action.get('op')) is not str:
        raise ValueError('Expected a fixed USB operation')
    op = action['op']
    allowed = {'move': {'op', 'dx', 'dy'}, 'click': {'op', 'button', 'hold_ms'},
               'wheel': {'op', 'steps'}, 'key': {'op', 'keys', 'hold_ms'},
               'drag': {'op', 'button', 'dx', 'dy', 'hold_ms'},
               'glide': {'op', 'dx', 'dy', 'duration_ms'}}
    if op not in allowed or set(action) != allowed[op]:
        raise ValueError('Unsupported USB operation fields')
    if 'button' in action and (type(action['button']) is not str or action['button'] not in BUTTONS):
        raise ValueError('Unsupported mouse button')
    for field in ('dx', 'dy', 'steps', 'hold_ms', 'duration_ms'):
        if field in action:
            if field == 'duration_ms':
                minimum, limit = 40, 450
            elif field == 'hold_ms':
                minimum, limit = 20, 1000
            elif op in ('drag', 'glide') and field in ('dx', 'dy'):
                minimum, limit = -4096, 4096
            else:
                minimum, limit = -127, 127
            if type(action[field]) is not int or not minimum <= action[field] <= limit:
                raise ValueError('USB operation is outside bounded limits')
    if op == 'glide' and action['dx'] == 0 and action['dy'] == 0:
        raise ValueError('Glide delta cannot be zero')
    if op == 'key':
        keyboard_packet(action['keys'])
    return action


def validate_state(action):
    """v3 only: complete held state, renewed within one second; no toggles.

    dx/dy (both, -127..127) move the mouse in the same report, keeping the held
    buttons down (2026-10-10). Only a Pi that answers ma-hid-caps-v5 accepts them.
    """
    fields=set(action) if isinstance(action,dict) else None
    if fields not in ({'op','keys','buttons'},{'op','keys','buttons','dx','dy'}) or action['op']!='state':
        raise ValueError('Expected a fixed held-state report')
    for field in ('dx','dy'):
        if field in action and (type(action[field]) is not int or not -127<=action[field]<=127):
            raise ValueError('USB operation is outside bounded limits')
    keys,buttons=action['keys'],action['buttons']
    if not isinstance(keys,list) or not isinstance(buttons,list):
        raise ValueError('Expected key and button lists')
    if keys:
        keyboard_packet(keys)
    if len(buttons)>5 or any(type(b) is not str or b not in BUTTONS for b in buttons) or len(set(buttons))!=len(buttons):
        raise ValueError('Unknown or repeated held button')
    return action
