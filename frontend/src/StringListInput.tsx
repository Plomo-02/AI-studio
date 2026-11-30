import { useEffect, useRef, useState } from 'react';

export function StringListInput({ label, placeholder, value, disabled, onChange }: { label: string; placeholder?: string; value: string[]; disabled: boolean; onChange: (value: string[]) => void }) {
  const serialized = JSON.stringify(value);
  const lastValue = useRef(serialized);
  const [text, setText] = useState(value.join(', '));
  useEffect(() => {
    if (serialized !== lastValue.current) { setText(value.join(', ')); lastValue.current = serialized; }
  }, [serialized]);
  return <input aria-label={label} placeholder={placeholder} disabled={disabled} value={text} onChange={e => {
    setText(e.target.value);
    const values = e.target.value.split(',').map(item => item.trim()).filter(Boolean);
    lastValue.current = JSON.stringify(values); onChange(values);
  }}/>;
}
