import { useEffect, useRef, useState } from 'react';
import { useUIPreferences } from './uiPreferences';

export function parseRepeatInitialState(raw: string): Record<string, unknown> {
  const parsed: unknown = JSON.parse(raw);
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('Initial state must be a JSON object.');
  }
  return parsed as Record<string, unknown>;
}

export function RepeatNodeFields({
  parameters,
  onChange,
  disabled,
}: {
  parameters: Record<string, unknown>;
  onChange: (key: string, value: unknown) => void;
  disabled: boolean;
}) {
  const { tr } = useUIPreferences();
  const [initialState, setInitialState] = useState(() => JSON.stringify(parameters.initial_state ?? {}, null, 2));
  const [maxIterDraft, setMaxIterDraft] = useState(String(parameters.max_iterations ?? 3));
  const [stateError, setStateError] = useState('');
  const syncedState = useRef(JSON.stringify(parameters.initial_state ?? {}));

  useEffect(() => {
    setMaxIterDraft(String(parameters.max_iterations ?? 3));
  }, [parameters.max_iterations]);

  useEffect(() => {
    const serialized = JSON.stringify(parameters.initial_state ?? {});
    if (serialized === syncedState.current) return;
    syncedState.current = serialized;
    setInitialState(JSON.stringify(parameters.initial_state ?? {}, null, 2));
    setStateError('');
  }, [parameters.initial_state]);

  return (
    <div className="studio-parameter-fields">
      <label>
        {tr('Stato iniziale (JSON)', 'Initial state (JSON)')}
        <textarea
          aria-label={tr('Stato iniziale ripeti in JSON', 'Repeat initial state JSON')}
          rows={4}
          value={initialState}
          disabled={disabled}
          onChange={event => {
            setInitialState(event.target.value);
            try {
              const parsed = parseRepeatInitialState(event.target.value);
              syncedState.current = JSON.stringify(parsed);
              onChange('initial_state', parsed);
              setStateError('');
            } catch (cause) {
              setStateError(cause instanceof Error ? cause.message : String(cause));
            }
          }}
        />
      </label>
      {stateError && <small className="studio-field-error" role="alert">{stateError}</small>}
      <label>
        {tr('Massimo iterazioni', 'Maximum iterations')}
        <input
          type="number"
          min={1}
          max={8}
          step={1}
          value={maxIterDraft}
          disabled={disabled}
          onChange={event => {
            const raw = event.target.value;
            setMaxIterDraft(raw);
            if (raw === '') return;
            const count = Number(raw);
            if (Number.isInteger(count) && count >= 1 && count <= 8) onChange('max_iterations', count);
          }}
          onBlur={() => setMaxIterDraft(String(parameters.max_iterations ?? 3))}
        />
      </label>
      <label>
        {tr('Esito al limite', 'Outcome at iteration limit')}
        <select
          aria-label={tr('Esito al limite delle iterazioni', 'Outcome at iteration limit')}
          value={String(parameters.limit_outcome ?? 'last_result')}
          disabled={disabled}
          onChange={event => onChange('limit_outcome', event.target.value)}
        >
          <option value="last_result">{tr('Mantieni ultimo risultato', 'Keep last result')}</option>
          <option value="error">{tr('Segnala errore', 'Return an error')}</option>
        </select>
      </label>
      <small>
        {tr(
          'Il corpo trasferisce lo stato tra iterazioni; continua finché l’uscita Booleano è vera o raggiunge il limite.',
          'The body transfers state between iterations; it continues while the Boolean output is true or until the limit.',
        )}
      </small>
    </div>
  );
}
