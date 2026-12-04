import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

export interface XtbFile {
  id: string;      // ruta relativa dentro de xtb/
  name: string;
  rel: string;
  subdir: string;
  size: number;
  mtime: string;
  account_currency: string;
}

export interface FileOpResult {
  ok: boolean;
  saved?: string[];
  deleted?: string;
  regenerated?: unknown;
  files?: XtbFile[];
  error?: string;
}

@Injectable({ providedIn: 'root' })
export class FileService {
  private readonly http = inject(HttpClient);

  list(): Observable<{ xtb_dir: string; files: XtbFile[] }> {
    return this.http.get<{ xtb_dir: string; files: XtbFile[] }>('api/files');
  }

  upload(file: File, subdir = ''): Observable<FileOpResult> {
    const form = new FormData();
    form.append('file', file, file.name);
    if (subdir) form.append('subdir', subdir);
    return this.http.post<FileOpResult>('api/files/upload', form);
  }

  delete(id: string): Observable<FileOpResult> {
    return this.http.delete<FileOpResult>('api/files/' + encodeURIComponent(id));
  }

  regenerate(): Observable<{ ok: boolean; stderr?: string; stdout?: string }> {
    return this.http.post<{ ok: boolean; stderr?: string; stdout?: string }>('api/regenerate', {});
  }
}
