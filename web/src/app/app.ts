import { Component, computed, ElementRef, inject, signal, ViewChild } from '@angular/core';
import { CapitalChartComponent } from './capital-chart.component';
import { CapitalService } from './capital.service';
import { FileService, XtbFile } from './file.service';
import { computeFilteredSummary } from './filtered-summary';
import { CapitalData, FilteredSummary, Manifest, PositionSnapshot } from './models';
import { APP_BUILD_TIMESTAMP } from './build-info.generated';

interface Choice { id: string; label: string; json: string; }
interface DailyVariation {
  difference: number | null;
  percentage: number | null;
}
interface TickerVariation {
  ticker: string;
  previousValue: number;
  closingValue: number;
  percentage: number | null;
}

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CapitalChartComponent],
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App {
  private readonly svc = inject(CapitalService);
  private readonly filesSvc = inject(FileService);
  @ViewChild('movementScroll') private movementScroll?: ElementRef<HTMLDivElement>;

  // --- Mantenimiento de ficheros XTB ---
  readonly files = signal<XtbFile[]>([]);
  readonly xtbDir = signal<string>('xtb');
  readonly uploadSubdir = signal<string>('');
  readonly fileMsg = signal<string | null>(null);
  readonly fileBusy = signal<boolean>(false);
  readonly showFiles = signal<boolean>(false);

  readonly manifest = signal<Manifest | null>(null);
  readonly data = signal<CapitalData | null>(null);
  readonly loading = signal(true);
  readonly error = signal<string | null>(null);
  readonly selectedId = signal<string | null>(null);
  readonly selectedJson = signal<string | null>(null);
  readonly fromDate = signal<string>('');
  readonly toDate = signal<string>('');
  readonly expandedMovementDay = signal<string | null>(null);
  readonly expandedVariationDay = signal<string | null>(null);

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
  readonly lastUpdated = computed(() => this.fmtTimestamp(APP_BUILD_TIMESTAMP));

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
  readonly dailyVariations = computed(() => {
    const days = this.data()?.days ?? [];
    const variations = new Map<string, DailyVariation>();
    days.forEach((day, index) => {
      const previousTotal = index > 0 ? days[index - 1].total : null;
      const difference = previousTotal === null ? null : day.total - previousTotal;
      const percentage = previousTotal !== null && Math.abs(previousTotal) > 1e-9 && difference !== null
        ? difference / previousTotal
        : null;
      variations.set(day.date, { difference, percentage });
    });
    return variations;
  });
  readonly tickerVariations = computed(() => {
    const days = this.data()?.days ?? [];
    const variationsByDate = new Map<string, TickerVariation[]>();
    const valuesByTicker = (positions: PositionSnapshot[] = []) => {
      const values = new Map<string, number>();
      positions.forEach((position) => {
        values.set(position.ticker, (values.get(position.ticker) ?? 0) + position.value);
      });
      return values;
    };
    days.forEach((day, index) => {
      const previousValues = valuesByTicker(index > 0 ? days[index - 1].positions : []);
      const closingValues = valuesByTicker(day.positions);
      const tickers = [...new Set([...previousValues.keys(), ...closingValues.keys()])].sort();
      const changes = tickers.map((ticker) => {
        const previousValue = previousValues.get(ticker) ?? 0;
        const closingValue = closingValues.get(ticker) ?? 0;
        const percentage = Math.abs(previousValue) > 1e-9
          ? (closingValue - previousValue) / Math.abs(previousValue)
          : null;
        return { ticker, previousValue, closingValue, percentage };
      });
      variationsByDate.set(day.date, changes);
    });
    return variationsByDate;
  });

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

  scrollToDay(date: string): void {
    const container = this.movementScroll?.nativeElement;
    if (!container) return;
    const row = Array.from(container.querySelectorAll<HTMLTableRowElement>('tr[data-date]'))
      .find((item) => item.dataset['date'] === date);
    if (!row) return;

    const containerRect = container.getBoundingClientRect();
    const rowTop = container.scrollTop + row.getBoundingClientRect().top - containerRect.top;
    const centeredTop = rowTop - (container.clientHeight - row.offsetHeight) / 2;
    container.scrollTo({ top: Math.max(0, centeredTop), behavior: 'smooth' });
  }

  toggleMovements(date: string): void {
    this.expandedMovementDay.update((expanded) => expanded === date ? null : date);
  }

  toggleVariation(date: string): void {
    this.expandedVariationDay.update((expanded) => expanded === date ? null : date);
  }

  constructor() {
    this.loadManifest();
    this.reloadFiles();
  }

  loadManifest(): void {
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

  // --- Mantenimiento de ficheros XTB ---
  reloadFiles(): void {
    this.filesSvc.list().subscribe({
      next: (r) => { this.files.set(r.files ?? []); this.xtbDir.set(r.xtb_dir ?? 'xtb'); },
      error: () => this.files.set([]),
    });
  }

  onUploadPicked(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    this.uploadFile(file);
    input.value = ''; // permitir volver a subir el mismo
  }

  uploadFile(file: File): void {
    if (!file.name.toLowerCase().endsWith('.xlsx')) {
      this.fileMsg.set('Solo se admiten ficheros .xlsx de XTB.');
      return;
    }
    this.fileBusy.set(true);
    this.fileMsg.set(`Subiendo ${file.name}…`);
    this.filesSvc.upload(file, this.uploadSubdir()).subscribe({
      next: (r) => {
        this.fileBusy.set(false);
        if (r.ok) {
          this.fileMsg.set(`✓ ${file.name} añadido. Regenerando JSON…`);
          this.afterFilesChanged();
        } else {
          this.fileMsg.set('✗ ' + (r.error ?? 'No se pudo subir.'));
        }
      },
      error: (e) => { this.fileBusy.set(false); this.fileMsg.set('✗ Error al subir: ' + String(e)); },
    });
  }

  deleteFile(f: XtbFile): void {
    const ok = confirm(`¿Eliminar ${f.rel}?\nSe volverán a generar los datos.`);
    if (!ok) return;
    this.fileBusy.set(true);
    this.fileMsg.set(`Eliminando ${f.name}…`);
    this.filesSvc.delete(f.id).subscribe({
      next: (r) => {
        this.fileBusy.set(false);
        if (r.ok) { this.fileMsg.set(`✓ ${f.name} eliminado. Regenerando JSON…`); this.afterFilesChanged(); }
        else this.fileMsg.set('✗ ' + (r.error ?? 'No se pudo eliminar.'));
      },
      error: (e) => { this.fileBusy.set(false); this.fileMsg.set('✗ Error al eliminar: ' + String(e)); },
    });
  }

  regenerateNow(): void {
    this.fileBusy.set(true);
    this.fileMsg.set('Regenerando JSON…');
    this.filesSvc.regenerate().subscribe({
      next: (r) => { this.fileBusy.set(false); this.fileMsg.set(r.ok ? '✓ Datos regenerados.' : '✗ Fallo al regenerar.'); this.afterFilesChanged(); },
      error: (e) => { this.fileBusy.set(false); this.fileMsg.set('✗ ' + String(e)); },
    });
  }

  private afterFilesChanged(): void {
    this.reloadFiles();
    // recargar manifest + datos actuales (la regeneración ya corrió en el servidor)
    setTimeout(() => this.loadManifest(), 100);
  }

  fmtSize(n: number): string {
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
    return (n / 1024 / 1024).toFixed(1) + ' MB';
  }

  select(id: string, json: string): void {
    this.selectedId.set(id);
    this.selectedJson.set(json);
    this.expandedMovementDay.set(null);
    this.expandedVariationDay.set(null);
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
  fmtMovementMoney(v: number | null, currency: string | null): string {
    if (v === null || Number.isNaN(v)) return '—';
    return v.toLocaleString('es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) +
      ' ' + (currency ?? this.currency());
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
  fmtTime(iso: string): string {
    return iso.slice(11, 16) || '—';
  }
  fmtTimestamp(iso: string | undefined): string {
    if (!iso) return '—';
    const timestamp = new Date(iso);
    if (Number.isNaN(timestamp.getTime())) return iso;
    return timestamp.toLocaleString('es-ES');
  }
}
