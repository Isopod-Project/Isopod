// A dropped or chosen folder as its files, each under its path that starts with the folder's name

export type Upload = { name: string; files: { path: string; file: File }[] };

// Not part of what's in the folder: .git, .DS_Store and such
const isHidden = (path: string) => path.split("/").some(part => part.startsWith("."));

async function readEntry(entry: FileSystemEntry, path: string, into: Upload["files"]) {
   if (isHidden(path)) return;
   if (entry.isFile) {
      into.push({ path, file: await new Promise<File>((resolve, reject) => (entry as FileSystemFileEntry).file(resolve, reject)) });
      return;
   }
   const reader = (entry as FileSystemDirectoryEntry).createReader();
   // It gives some at a time, and none at the end
   for (;;) {
      const some = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject));
      if (!some.length) return;
      for (const child of some) await readEntry(child, `${path}/${child.name}`, into);
   }
}

/** Call it in the drop event itself: what was dropped can't be read after it. */
export function droppedUploads(data: DataTransfer): Promise<Upload[]> {
   const entries = [...data.items].map(item => item.webkitGetAsEntry()).filter(entry => entry !== null);
   return Promise.all(entries.map(async entry => {
      const files: Upload["files"] = [];
      await readEntry(entry, entry.name, files);
      return { name: entry.name, files };
   }));
}

/** The files of an <input webkitdirectory>, which chooses one folder. */
export function folderUpload(files: File[]): Upload {
   const kept = files.map(file => ({ path: file.webkitRelativePath || file.name, file })).filter(({ path }) => !isHidden(path));
   return { name: (files[0]?.webkitRelativePath || "").split("/")[0], files: kept };
}
