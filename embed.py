import json
from pathlib import Path

print("primitive Assets")
for name, file in [('html', 'web.html'), ('js', 'web.js'),
                   ('css', 'web.css'), ('mode', 'mode-pony.js')]:
    text = Path('static', file).read_bytes().decode('utf-8')
    print(f'  fun {name}(): String => {json.dumps(text, ensure_ascii=False)}')
