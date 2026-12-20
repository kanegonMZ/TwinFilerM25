"""Emit Shift-JIS display strings as numeric bytes for the ASCII assembler."""
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def write_asm_messages():
    catalog = json.loads((ROOT/'src/messages.json').read_text('utf-8'))
    sources = {p:p.read_text('ascii') for p in (ROOT/'src').glob('*.asm')}
    for label, spec in catalog.items():
        raw = spec['text'].encode('cp932')
        if len(raw) > spec.get('max_bytes',78):
            raise ValueError(f'{label}: {len(raw)} display bytes exceed the line limit')
        if 'fixed_bytes' in spec and len(raw) != spec['fixed_bytes']:
            raise ValueError(f'{label}: fixed display width changed')
        payload = raw+(b'\0' if spec.get('terminate',True) else b'')
        lines = [f'{label}: ; Shift-JIS message, generated from messages.json']
        lines += ['        DB '+','.join(f'0{v:02X}h' for v in payload[i:i+16])
                  for i in range(0,len(payload),16)]
        lines += [f'; end message: {label}']
        replacement = '\n'.join(lines)
        pattern = rf'^{label}: ; Shift-JIS message[^\n]*\n.*?^; end message: {label}$'
        owners = []
        for p,source in sources.items():
            updated,n = re.subn(pattern,lambda _:replacement,source,flags=re.M|re.S)
            if not n:
                updated,n = re.subn(rf'^{label}:\s+DB[^\n]*$',lambda _:replacement,source,flags=re.M)
            if n:
                owners.append(p)
                sources[p] = updated
        if len(owners) != 1:
            raise ValueError(f'{label}: expected exactly one source definition')
    for p,source in sources.items():
        if source != p.read_text('ascii'):
            p.write_text(source,'ascii')


if __name__ == '__main__':
    write_asm_messages()
