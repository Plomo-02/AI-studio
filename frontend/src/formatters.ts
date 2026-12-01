/** Format a stored document identifier for display in UI lists and citations. */
export const shortName = (name: string): string =>
  name.replace(/^documents\//, '').replace(/\.md$/i, '').replace(/__/g, ' / ');
