import { userStorage } from './userStorage';

export const datasetSelectedEvent = 'ragstudio:dataset-selected';
export const datasetKey = (indexId: string) => `ragstudio.dataset.${indexId}`;
export function selectDataset(indexId: string, datasetId: string) {
  userStorage.setItem(datasetKey(indexId), datasetId);
  window.dispatchEvent(new CustomEvent(datasetSelectedEvent, { detail: { indexId, datasetId } }));
}
