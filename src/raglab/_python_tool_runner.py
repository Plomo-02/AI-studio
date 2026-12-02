"""Isolated subprocess entrypoint for executing custom Python tools (`python -I`)."""

from __future__ import annotations

import contextlib
import io
import json
import sys


class _OutputLimitError(ValueError):
    pass


class _BoundedStringWriter(io.TextIOBase):
    def __init__(self, max_bytes: int) -> None:
        self._max_bytes = max_bytes
        self._chunks: list[str] = []
        self._size = 0

    def writable(self) -> bool:
        return True

    def write(self, s: str) -> int:
        if not isinstance(s, str):
            s = str(s)
        encoded_len = len(s.encode("utf-8", errors="replace"))
        if self._size + encoded_len > self._max_bytes:
            raise _OutputLimitError(
                f"Output stdout oltre il limite configurato ({self._max_bytes} byte)"
            )
        self._chunks.append(s)
        self._size += encoded_len
        return len(s)

    def getvalue(self) -> str:
        return "".join(self._chunks)


def main() -> int:
    real_stdout = sys.stdout
    try:
        raw_input = sys.stdin.buffer.read().decode("utf-8")
        payload = json.loads(raw_input)
        code = payload["code"]
        args = payload.get("args") or {}
        context = payload.get("context") or {}
        max_output_bytes = int(payload.get("max_output_bytes") or 65536)
    except Exception as exc:  # noqa: BLE001
        envelope = {"ok": False, "kind": "protocol", "error": f"Payload runner non valido: {exc}"}
        real_stdout.write(json.dumps(envelope, ensure_ascii=False))
        real_stdout.flush()
        return 1

    stdout_buf = _BoundedStringWriter(max_output_bytes)
    stderr_buf = _BoundedStringWriter(max_output_bytes)
    try:
        namespace: dict[str, object] = {"__name__": "__raglab_tool__"}
        with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
            compiled = compile(code, "<python_tool>", "exec")
            exec(compiled, namespace)  # noqa: S102
            fn = namespace.get("run")
            if not callable(fn):
                raise ValueError("Lo script Python deve definire la funzione run(args, context)")
            result = fn(args, context)
        serialized_result = json.dumps(result, ensure_ascii=False, allow_nan=False)
        if len(serialized_result.encode("utf-8")) > max_output_bytes:
            raise _OutputLimitError(
                f"Risultato JSON oltre il limite configurato ({max_output_bytes} byte)"
            )
        captured_out = stdout_buf.getvalue()
        if len(captured_out.encode("utf-8")) + len(serialized_result.encode("utf-8")) > max_output_bytes:
            raise _OutputLimitError(
                f"Output complessivo oltre il limite configurato ({max_output_bytes} byte)"
            )
        envelope = {"ok": True, "result": result, "stdout": captured_out}
        real_stdout.write(json.dumps(envelope, ensure_ascii=False, allow_nan=False))
        real_stdout.flush()
        return 0
    except _OutputLimitError as exc:
        envelope = {"ok": False, "kind": "output_limit", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        err_text = f"{type(exc).__name__}: {exc}".strip()
        stderr_tail = stderr_buf.getvalue().strip()
        if stderr_tail:
            err_text = f"{err_text} ({stderr_tail[:300]})"
        envelope = {"ok": False, "kind": "runtime", "error": err_text[:1000]}

    real_stdout.write(json.dumps(envelope, ensure_ascii=False))
    real_stdout.flush()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
