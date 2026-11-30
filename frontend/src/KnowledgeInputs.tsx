import { useEffect, useState } from 'react';

export function CommaList({ label, value, onChange, disabled, placeholder = '', uppercase = false }: {
  label: string; value: unknown; onChange: (value: string[]) => void; disabled: boolean; placeholder?: string; uppercase?: boolean;
}) {
  const values = (value ?? []) as string[];
  const [text, setText] = useState(values.join(', '));
  const signature = JSON.stringify(values);
  const parse = (raw: string) => raw.split(',').map(v => uppercase ? v.trim().toUpperCase() : v.trim()).filter(Boolean);
  useEffect(() => { if (JSON.stringify(parse(text)) !== signature) setText(values.join(', ')); }, [signature]);
  return <label>{label}<input aria-label={label} disabled={disabled} value={text} placeholder={placeholder} onChange={e => { setText(e.target.value); onChange(parse(e.target.value)); }}/></label>;
}
