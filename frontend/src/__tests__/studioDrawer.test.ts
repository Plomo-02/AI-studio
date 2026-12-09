import { describe, expect, it } from 'vitest';
import {
  INITIAL_STUDIO_PANEL_STATE,
  closeStudioDrawer,
  closeStudioInspector,
  getDrawerWidthVariant,
  openStudioDrawer,
  openStudioInspector,
  toggleStudioDrawer,
  transitionOnRunComplete,
  transitionOnRunStart,
} from '../studioDrawer';

describe('studioDrawer', () => {
  it('starts with both drawer and inspector closed', () => {
    expect(INITIAL_STUDIO_PANEL_STATE).toEqual({
      drawerTab: null,
      inspectorOpen: false,
    });
  });

  it('enforces mutual exclusion between the right drawer and node inspector', () => {
    const withInspector = openStudioInspector(INITIAL_STUDIO_PANEL_STATE);
    expect(withInspector).toEqual({ drawerTab: null, inspectorOpen: true });

    const withDrawer = openStudioDrawer(withInspector, 'validation');
    expect(withDrawer).toEqual({ drawerTab: 'validation', inspectorOpen: false });

    const backToInspector = openStudioInspector(withDrawer);
    expect(backToInspector).toEqual({ drawerTab: null, inspectorOpen: true });

    expect(closeStudioInspector(backToInspector)).toEqual({ drawerTab: null, inspectorOpen: false });
  });

  it('toggles a drawer tab open/closed and switches directly between tabs', () => {
    const opened = toggleStudioDrawer(INITIAL_STUDIO_PANEL_STATE, 'run');
    expect(opened).toEqual({ drawerTab: 'run', inspectorOpen: false });

    const switched = toggleStudioDrawer(opened, 'trace');
    expect(switched).toEqual({ drawerTab: 'trace', inspectorOpen: false });

    const closed = toggleStudioDrawer(switched, 'trace');
    expect(closed).toEqual({ drawerTab: null, inspectorOpen: false });

    expect(closeStudioDrawer(opened)).toEqual({ drawerTab: null, inspectorOpen: false });
  });

  it('transitions to Live Trace on run start and returns to Run & Result on completion only if still on trace', () => {
    const started = transitionOnRunStart({ drawerTab: null, inspectorOpen: true });
    expect(started).toEqual({ drawerTab: 'trace', inspectorOpen: false });

    expect(transitionOnRunComplete(started)).toEqual({ drawerTab: 'run', inspectorOpen: false });

    const userClosedDuringRun = closeStudioDrawer(started);
    expect(transitionOnRunComplete(userClosedDuringRun)).toEqual(userClosedDuringRun);

    const userSwitchedToValidation = openStudioDrawer(started, 'validation');
    expect(transitionOnRunComplete(userSwitchedToValidation)).toEqual(userSwitchedToValidation);
  });

  it('uses wide drawer variant only for experiments', () => {
    expect(getDrawerWidthVariant('experiments')).toBe('wide');
    expect(getDrawerWidthVariant('run')).toBe('standard');
    expect(getDrawerWidthVariant('trace')).toBe('standard');
    expect(getDrawerWidthVariant('validation')).toBe('standard');
  });
});
