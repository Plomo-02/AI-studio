export const SUPPORTED_UPLOAD_EXTENSIONS = /\.(md|pdf|docx|xlsx|csv|pptx|html?|png|jpe?g|webp)$/i;

export interface FolderUploadEntry {
  file: File;
  relativePath: string;
}

export interface FolderUploadResult {
  entries: FolderUploadEntry[];
  skippedCount: number;
  folderName: string;
}

export function prepareFolderUpload(files: File[]): FolderUploadResult {
  const entries: FolderUploadEntry[] = [];
  let skippedCount = 0;

  const rawPaths = files.map(file => {
    const rel = (file as File & { webkitRelativePath?: string }).webkitRelativePath;
    return (rel && rel.trim() ? rel : file.name).replace(/\\/g, '/').replace(/^\/+/, '');
  });

  const firstSegments = rawPaths.map(p => (p.includes('/') ? p.split('/')[0] : ''));
  const commonRoot =
    firstSegments.length > 0 &&
    firstSegments[0] !== '' &&
    firstSegments.every(seg => seg === firstSegments[0])
      ? firstSegments[0]
      : '';

  for (let i = 0; i < files.length; i += 1) {
    const file = files[i];
    const rawPath = rawPaths[i];
    const stripped =
      commonRoot && rawPath.startsWith(`${commonRoot}/`)
        ? rawPath.slice(commonRoot.length + 1)
        : rawPath;
    const relativePath = stripped || file.name;
    if (!SUPPORTED_UPLOAD_EXTENSIONS.test(relativePath)) {
      skippedCount += 1;
      continue;
    }
    entries.push({ file, relativePath });
  }

  return { entries, skippedCount, folderName: commonRoot };
}
