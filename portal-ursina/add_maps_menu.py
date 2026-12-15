"""Добавляет в меню «Сквозняка» кнопку «Карты Portal» (запускает portal_maps.py). Запускать один раз."""
import re
p = 'skvoznyak.py'
s = open(p, encoding='utf-8').read()
if 'open_maps' in s:
    print('уже добавлено')
    raise SystemExit
s = s.replace('''def toggle_menu():''', '''def open_maps():
    import sys
    save()
    os.execv(sys.executable, [sys.executable, os.path.join(HERE, 'portal_maps.py')])


def toggle_menu():''', 1)
old = '''    b.on_click = start_editor
'''
new = '''    b.on_click = start_editor
    if os.path.isdir(os.path.join(HERE, 'maps')):
        b = Button(parent=menu, text='Карты Portal', scale=(.6, .065), x=.31, y=.3 - (len(LEVELS) % 7 + 1) * .072,
                   color=color.rgba32(30, 90, 120, 235))
        b.on_click = open_maps
'''
assert s.count(old) == 1, 'не нашёл место в toggle_menu'
s = s.replace(old, new, 1)
open(p, 'w', encoding='utf-8').write(s)
print('ok')
