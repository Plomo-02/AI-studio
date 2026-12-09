export type StudioDrawerTab = 'run' | 'trace' | 'validation' | 'experiments';

export interface StudioPanelState {
  drawerTab: StudioDrawerTab | null;
  inspectorOpen: boolean;
}

export const INITIAL_STUDIO_PANEL_STATE: StudioPanelState = {
  drawerTab: null,
  inspectorOpen: false,
};

export function openStudioDrawer(_state: StudioPanelState, tab: StudioDrawerTab): StudioPanelState {
  return { drawerTab: tab, inspectorOpen: false };
}

export function toggleStudioDrawer(state: StudioPanelState, tab: StudioDrawerTab): StudioPanelState {
  if (state.drawerTab === tab) {
    return { ...state, drawerTab: null };
  }
  return { drawerTab: tab, inspectorOpen: false };
}

export function closeStudioDrawer(state: StudioPanelState): StudioPanelState {
  if (state.drawerTab === null) return state;
  return { ...state, drawerTab: null };
}

export function openStudioInspector(_state: StudioPanelState): StudioPanelState {
  return { drawerTab: null, inspectorOpen: true };
}

export function closeStudioInspector(state: StudioPanelState): StudioPanelState {
  if (!state.inspectorOpen) return state;
  return { ...state, inspectorOpen: false };
}

export function transitionOnRunStart(_state: StudioPanelState): StudioPanelState {
  return { drawerTab: 'trace', inspectorOpen: false };
}

export function transitionOnRunComplete(state: StudioPanelState): StudioPanelState {
  if (state.drawerTab !== 'trace') return state;
  return { ...state, drawerTab: 'run' };
}

export function getDrawerWidthVariant(tab: StudioDrawerTab): 'standard' | 'wide' {
  return tab === 'experiments' ? 'wide' : 'standard';
}
