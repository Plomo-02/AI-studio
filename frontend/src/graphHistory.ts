export interface GraphHistoryOptions<T> {
  maxSize?: number;
  isEqual?: (a: T, b: T) => boolean;
  onChange?: () => void;
}

interface PendingDebounce<T> {
  key: string;
  snapshot: T;
  timer: ReturnType<typeof setTimeout> | null;
}

interface TickBatch<T> {
  entries: { key: string; debounce: boolean; delayMs: number }[];
  snapshot: T;
}

/**
 * Undo/Redo history manager with debounced text/numeric merging
 * and atomic multi-step batching.
 */
export class GraphHistory<T> {
  private _past: T[] = [];
  private _present: T;
  private _future: T[] = [];
  private readonly maxSize: number;
  private readonly isEqual: (a: T, b: T) => boolean;
  private readonly onChange?: () => void;
  private pending: PendingDebounce<T> | null = null;
  private tickBatch: TickBatch<T> | null = null;
  private batchDepth = 0;
  private batchStart: T | undefined;
  private batchHasStart = false;

  constructor(initial: T, options: GraphHistoryOptions<T> = {}) {
    this._present = initial;
    this.maxSize = Math.max(1, options.maxSize ?? 50);
    this.isEqual = options.isEqual ?? Object.is;
    this.onChange = options.onChange;
  }

  get present(): T {
    return this._present;
  }

  private hasPendingChange(): boolean {
    return (
      (this.pending !== null && !this.isEqual(this._present, this.pending.snapshot)) ||
      (this.tickBatch !== null && !this.isEqual(this._present, this.tickBatch.snapshot))
    );
  }

  get undoCount(): number {
    return this._past.length + (this.hasPendingChange() ? 1 : 0);
  }

  get redoCount(): number {
    return this._future.length;
  }

  get canUndo(): boolean {
    return this.undoCount > 0;
  }

  get canRedo(): boolean {
    return this._future.length > 0;
  }

  reset(initial: T): void {
    this.clearPendingTimer();
    this.pending = null;
    this.tickBatch = null;
    this.batchDepth = 0;
    this.batchStart = undefined;
    this.batchHasStart = false;
    this._past = [];
    this._future = [];
    this._present = initial;
    this.onChange?.();
  }

  pushSnapshot(snapshot: T): void {
    if (this.batchDepth > 0) {
      this._present = snapshot;
      this._future = [];
      return;
    }

    this.flushTickBatch();
    this.commitPending(false);
    if (this.isEqual(this._present, snapshot)) {
      return;
    }

    this.pushToPast(this._present);
    this._present = snapshot;
    this._future = [];
    this.onChange?.();
  }

  pushDebounced(snapshot: T, key: string, delayMs = 400): void {
    if (this.batchDepth > 0) {
      this.pushSnapshot(snapshot);
      return;
    }

    this.flushTickBatch();
    if (this.pending && this.pending.key !== key) {
      this.commitPending(false);
    }

    this.clearPendingTimer();
    this._future = [];

    const timer = setTimeout(() => {
      this.commitPending(true);
    }, Math.max(0, delayMs));

    const hadPending = this.pending !== null;
    this.pending = { key, snapshot, timer };
    if (!hadPending) {
      this.onChange?.();
    }
  }

  /** Coalesce synchronous multi-field updates in one microtask into one atomic Undo snapshot. */
  pushCoalesced(snapshot: T, key: string, debounce: boolean, delayMs = 400): void {
    if (this.batchDepth > 0) {
      this.pushSnapshot(snapshot);
      return;
    }

    if (!this.tickBatch) {
      this.tickBatch = { entries: [{ key, debounce, delayMs }], snapshot };
      this._future = [];
      this.onChange?.();
      queueMicrotask(() => this.flushTickBatch());
      return;
    }

    this.tickBatch.entries.push({ key, debounce, delayMs });
    this.tickBatch.snapshot = snapshot;
  }

  private flushTickBatch(): void {
    if (!this.tickBatch) return;
    const { entries, snapshot } = this.tickBatch;
    this.tickBatch = null;
    if (entries.length === 1 && entries[0].debounce) {
      this.pushDebounced(snapshot, entries[0].key, entries[0].delayMs);
    } else {
      this.pushSnapshot(snapshot);
    }
  }

  commitPending(notify = true): boolean {
    this.flushTickBatch();
    if (!this.pending) return false;
    this.clearPendingTimer();
    const { snapshot } = this.pending;
    this.pending = null;

    if (this.isEqual(this._present, snapshot)) {
      if (notify) this.onChange?.();
      return false;
    }

    this.pushToPast(this._present);
    this._present = snapshot;
    this._future = [];
    if (notify) this.onChange?.();
    return true;
  }

  beginBatch(): void {
    if (this.batchDepth === 0) {
      this.commitPending(false);
      this.batchStart = this._present;
      this.batchHasStart = true;
    }
    this.batchDepth += 1;
  }

  endBatch(): boolean {
    if (this.batchDepth === 0) return false;
    this.batchDepth -= 1;
    if (this.batchDepth > 0) return false;

    const start = this.batchStart as T;
    const hadStart = this.batchHasStart;
    this.batchStart = undefined;
    this.batchHasStart = false;

    if (!hadStart || this.isEqual(start, this._present)) {
      return false;
    }

    this.pushToPast(start);
    this._future = [];
    this.onChange?.();
    return true;
  }

  undo(): T | undefined {
    this.commitPending(false);
    if (!this._past.length) return undefined;

    const previous = this._past[this._past.length - 1];
    this._past = this._past.slice(0, -1);
    this._future = [...this._future, this._present];
    this._present = previous;
    this.onChange?.();
    return previous;
  }

  redo(): T | undefined {
    this.flushTickBatch();
    this.clearPendingTimer();
    this.pending = null;
    if (!this._future.length) return undefined;

    const next = this._future[this._future.length - 1];
    this._future = this._future.slice(0, -1);
    this.pushToPast(this._present);
    this._present = next;
    this.onChange?.();
    return next;
  }

  dispose(): void {
    this.clearPendingTimer();
    this.pending = null;
    this.tickBatch = null;
  }

  private pushToPast(entry: T): void {
    const combined = [...this._past, entry];
    this._past = combined.length > this.maxSize ? combined.slice(combined.length - this.maxSize) : combined;
  }

  private clearPendingTimer(): void {
    if (this.pending?.timer !== null && this.pending?.timer !== undefined) {
      clearTimeout(this.pending.timer);
      this.pending.timer = null;
    }
  }
}

export function createGraphHistory<T>(initial: T, options?: GraphHistoryOptions<T>): GraphHistory<T> {
  return new GraphHistory(initial, options);
}
