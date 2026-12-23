import { describe, expect, it } from 'vitest';
import { prepareFolderUpload } from '../uploadHelpers';

function makeFolderFile(name: string, webkitRelativePath: string): File {
  const file = new File(['sample'], name, { type: 'text/plain' });
  Object.defineProperty(file, 'webkitRelativePath', { value: webkitRelativePath });
  return file;
}

describe('prepareFolderUpload', () => {
  it('strips common root folder prefix and skips unsupported files', () => {
    const files = [
      makeFolderFile('api.md', 'corpus/api.md'),
      makeFolderFile('aster.md', 'corpus/servizi/aster.md'),
      makeFolderFile('.DS_Store', 'corpus/.DS_Store'),
      makeFolderFile('golden.json', 'corpus/golden.json'),
    ];

    const result = prepareFolderUpload(files);
    expect(result.folderName).toBe('corpus');
    expect(result.skippedCount).toBe(2);
    expect(result.entries.map(e => e.relativePath)).toEqual([
      'api.md',
      'servizi/aster.md',
    ]);
  });

  it('handles files without webkitRelativePath safely', () => {
    const files = [new File(['pdf'], 'report.pdf', { type: 'application/pdf' })];
    const result = prepareFolderUpload(files);
    expect(result.folderName).toBe('');
    expect(result.skippedCount).toBe(0);
    expect(result.entries.map(e => e.relativePath)).toEqual(['report.pdf']);
  });
});
