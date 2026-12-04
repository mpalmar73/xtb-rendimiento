import { Component, computed, inject, signal } from '@angular/core';
import { CapitalChartComponent } from './capital-chart.component';
import { CapitalService } from './capital.service';
import { computeFilteredSummary } from './filtered-summary';
import { CapitalData, FilteredSummary, Manifest } from './models';

interface Choice { id: string; label: string; json: string; }

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CapitalChartComponent],
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App {
  private readonly svc = inject(CapitalService);

  readonly manifest = signal<Manifest | null>(null);
  readonly data = signal<CapitalData | null>(null);
  readonly loading = signal(true);
  readonly error = signal<string | null>(null);
  readonly selectedId = signal<string | null>(null);
  readonly selectedJson = signal<string | null>(null);
  readonly fromDate = signal<string>('');
  readonly toDate = signal<string>('');

  readonly choices = computed<Choice[]>(() => {
    const m = this.manifest();
    if (!m) return [];
    const list: Choice[] = [];
    if (m.combined) {
      list.push({ id: m.combined.id, label: `★ TOTAL combinado (${m.combined.account_currency})`, json: m.combined.json });
    }
    for (const a of m.accounts ?? []) {
      list.push({ id: a.id, label: `${a.name} (${a.account_currency})`, json: a.json });
    }
    return list;
  });

  readonly currency = computed(() => this.data()?.account_currency ?? 'EUR');

  /** Días filtrados por desde/hasta. */
  readonly filtered = computed(() => {
    const d = this.data();
    if (!d) return [];
    const from = this.fromDate();
    const to = this.toDate();
    return d.days.filter((x) => (!from || x.date >= from) && (!to || x.date <= to));
  });

  /** Resumen recalculado para el rango filtrado (beneficios/pérdidas en ese tiempo). */
  readonly summary = computed<FilteredSummary>(() => computeFilteredSummary(this.filtered(), this.currency()));

  /** Posiciones abiertas al último día del rango. */
  readonly openPositions = computed(() => {
    const f = this.filtered();
    return f.length ? (f[f.length - 1].positions ?? []) : [];
  });

  /** Avisos del backend. */
  readonly warnings = computed(() => this.data()?.warnings ?? []);
  readonly resolvedSymbols = computed(() => this.data()?.resolved_symbols ?? []);
  readonly fullSummary = computed(() => this.data()?.summary ?? null);

  /** Detalle día a día del rango (más reciente arriba). */
  readonly filteredDaysDesc = computed(() => [...this.filtered()].sort((a, b) => b.date.localeCompare(a.date)));

  constructor() {
    this.svc.loadManifest().subscribe({
      next: (m) => {
        this.manifest.set(m);
        const first = m.combined ?? m.accounts?.[0];
        if (first) this.select(first.id, first.json);
        else { this.loading.set(false); this.error.set('No hay datos. Ejecuta scripts/regenerate.py.'); }
      },
      error: (e) => { this.loading.set(false); this.error.set('No se pudo cargar data/manifest.json. Ejecuta `python scripts/regenerate.py`. ' + String(e)); },
    });
  }

  select(id: string, json: string): void {
    this.selectedId.set(id);
    this.selectedJson.set(json);
    this.loading.set(true);
    this.error.set(null);
    this.svc.loadData(json).subscribe({
      next: (d) => {
        this.data.set(d);
        // rango inicial = todo
        this.fromDate.set(d.days[0]?.date ?? '');
        this.toDate.set(d.days[d.days.length - 1]?.date ?? '');
        this.loading.set(false);
      },
      error: (e) => { this.loading.set(false); this.error.set('No se pudo cargar ' + json + ': ' + String(e)); },
    });
  }

  onSelectChange(json: string): void {
    const c = this.choices().find((x) => x.json === json);
    if (c) this.select(c.id, c.json);
  }

  setFrom(v: string): void { this.fromDate.set(v); }
  setTo(v: string): void { this.toDate.set(v); }

  resetRange(): void {
    const d = this.data();
    if (!d) return;
    this.fromDate.set(d.days[0]?.date ?? '');
    this.toDate.set(d.days[d.days.length - 1]?.date ?? '');
  }

  /** Rangos rápidos. */
  preset(days: number | 'ytd' | 'all'): void {
    const d = this.data();
    if (!d || d.days.length === 0) return;
    const last = d.days[d.days.length - 1].date;
    this.toDate.set(last);
    if (days === 'all') { this.fromDate.set(d.days[0].date); return; }
    if (days === 'ytd') { this.fromDate.set(last.slice(0, 4) + '-01-01'); return; }
    const lastDate = new Date(last + 'T00:00:00');
    const from = new Date(lastDate);
    from.setDate(from.getDate() - days);
    this.fromDate.set(from.toISOString().slice(0, 10));
  }

  // helpers de formato
  fmtMoney(v: number | null | undefined): string {
    if (v === null || v === undefined || Number.isNaN(v)) return '—';
    return v.toLocaleString('es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' ' + this.currency();
  }
  fmtNum(v: number | null | undefined, decimals = 2): string {
    if (v === null || v === undefined || Number.isNaN(v)) return '—';
    return v.toLocaleString('es-ES', { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  }
  fmtPct(v: number | null | undefined): string {
    if (v === null || v === undefined || Number.isNaN(v)) return '—';
    return (v * 100).toLocaleString('es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' %';
  }
  fmtDate(iso: string | undefined): string {
    if (!iso) return '—';
    const [y, m, d] = iso.split('-');
    return `${d}/${m}/${y}`;
  }
}
