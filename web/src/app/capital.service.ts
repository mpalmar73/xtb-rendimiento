import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { CapitalData, Manifest } from './models';

@Injectable({ providedIn: 'root' })
export class CapitalService {
  private readonly http = inject(HttpClient);

  loadManifest(): Observable<Manifest> {
    return this.http.get<Manifest>('data/manifest.json');
  }

  loadData(json: string): Observable<CapitalData> {
    return this.http.get<CapitalData>('data/' + json);
  }
}
