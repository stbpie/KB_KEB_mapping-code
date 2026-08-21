import json
from pathlib import Path

p = [x for x in Path('.').glob('*.ipynb') if 'new_KB' in x.name][0]
nb = json.loads(p.read_text(encoding='utf-8'))
ns = {}
for i, c in enumerate(nb['cells']):
    if c.get('cell_type') != 'code':
        continue
    code = ''.join(c.get('source', []))
    print(f'--- executing cell {i} ---')
    exec(compile(code, f'{p.name}#cell{i}', 'exec'), ns)

print('--- done ---')
if 'summary_df' in ns:
    print('\nSUMMARY_DF')
    print(ns['summary_df'])
if 'complex_rate' in ns:
    print('complex_rate', ns['complex_rate'])
if 'unit_rate' in ns:
    print('unit_rate', ns['unit_rate'])
if 'match_df' in ns:
    print('match_rows', len(ns['match_df']))
if 'kb_unmatched_df' in ns:
    print('unmatched_rows', len(ns['kb_unmatched_df']))
