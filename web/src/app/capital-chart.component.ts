import { Component, computed, input } from '@angular/core';
import { DayCapital } from './models';

/** Gráfico SVG reactivo de evolución de capital (sin librerías externas). */
@Component({
  selector: 'app-capital-chart',
  standalone: true,
  template: `
    @if (days().length === 0) {
      <p class="muted">Sin datos para graficar.</p>
    } @else {
      <svg [attr.viewBox]="'0 0 ' + width + ' ' + height" class="chart" role="img"
           [attr.aria-label]="mode() === 'profit' ? 'Beneficio acumulado sin aportaciones ni retiradas' : 'Evolución diaria del capital'">
        <rect [attr.x]="padL" [attr.y]="padT" [attr.width]="w" [attr.height]="h" class="plot-bg" />
        @for (g of grid(); track g.y) {
          <line [attr.x1]="padL" [attr.y1]="g.y" [attr.x2]="padL + w" [attr.y2]="g.y" class="grid" />
          <text [attr.x]="padL - 8" [attr.y]="g.y + 4" class="axis-label" text-anchor="end">{{ g.label }}</text>
        }
        <line [attr.x1]="padL" [attr.y1]="y(baseline())" [attr.x2]="padL + w" [attr.y2]="y(baseline())"
              class="baseline" />
        @if (mode() === 'capital') {
          <polyline [attr.points]="cashPoints()" class="line-cash" fill="none" />
        }
        <polyline [attr.points]="mainPoints()" [class.line-total]="mode() === 'capital'"
                  [class.line-profit]="mode() === 'profit'" fill="none" />
        <!-- marcador en último punto -->
        <circle [attr.cx]="lastPoint().x" [attr.cy]="lastPoint().y" r="3.5"
                [class.dot-total]="mode() === 'capital'" [class.dot-profit]="mode() === 'profit'" />
        @for (xl of xLabels(); track xl.x) {
          <text [attr.x]="xl.x" [attr.y]="padT + h + 22" class="axis-label" [attr.text-anchor]="xl.anchor">{{ xl.label }}</text>
        }
      </svg>
      @if (mode() === 'capital') {
        <div class="legend">
          <span class="key key-total"></span> Capital total
          <span class="key key-cash"></span> Efectivo
          <span class="key key-base"></span> Capital inicial
        </div>
      } @else {
        <div class="legend"><span class="key key-profit"></span> Beneficio acumulado</div>
      }
    }
  `,
  styles: [`
    .chart { width: 100%; height: auto; }
    .plot-bg { fill: transparent; }
    .grid { stroke: var(--grid, #334155); stroke-width: 1; }
    .baseline { stroke: var(--muted, #94a3b8); stroke-width: 1; stroke-dasharray: 4 4; }
    .axis-label { fill: var(--muted, #94a3b8); font-size: 11px; }
    .line-total { stroke: var(--accent, #38bdf8); stroke-width: 2; }
    .line-cash { stroke: var(--cash, #a78bfa); stroke-width: 1.5; stroke-dasharray: 3 3; }
    .line-profit { stroke: var(--pos, #22c55e); stroke-width: 2; }
    .dot-total { fill: var(--accent, #38bdf8); }
    .dot-profit { fill: var(--pos, #22c55e); }
    .legend { color: var(--muted, #94a3b8); font-size: .85rem; margin-top: 8px; display: flex; gap: 18px; flex-wrap: wrap; }
    .key { display: inline-block; width: 14px; height: 3px; margin-right: 6px; vertical-align: middle; }
    .key-total { background: var(--accent, #38bdf8); }
    .key-cash { background: var(--cash, #a78bfa); }
    .key-base { background: var(--muted, #94a3b8); }
    .key-profit { background: var(--pos, #22c55e); }
    .muted { color: var(--muted, #94a3b8); }
  `],
})
export class CapitalChartComponent {
  readonly days = input<DayCapital[]>([]);
  readonly currency = input<string>('EUR');
  readonly mode = input<'capital' | 'profit'>('capital');

  readonly width = 1000;
  readonly height = 380;
  readonly padL = 78;
  readonly padR = 18;
  readonly padT = 18;
  readonly padB = 46;
  readonly w = this.width - this.padL - this.padR;
  readonly h = this.height - this.padT - this.padB;

  private readonly totals = computed(() => this.days().map((d) => d.total));
  private readonly cashes = computed(() => this.days().map((d) => d.cash));
  private readonly profits = computed(() => {
    const days = this.days();
    if (days.length === 0) return [];
    let netInflow = 0;
    return days.map((day, i) => {
      if (i > 0) netInflow += day.net_inflow;
      return day.total - days[0].total - netInflow;
    });
  });

  private readonly bounds = computed(() => {
    const vals = this.mode() === 'profit'
      ? [...this.profits(), 0]
      : [...this.totals(), ...this.cashes()];
    if (vals.length === 0) return { min: 0, max: 1 };
    let min = Math.min(...vals);
    let max = Math.max(...vals);
    if (max - min < 1e-9) max = min + 1;
    const span = max - min;
    return { min: min - span * 0.05, max: max + span * 0.05 };
  });

  readonly baseline = computed(() => this.mode() === 'profit' ? 0 : this.totals()[0] ?? 0);

  y(v: number): number {
    const { min, max } = this.bounds();
    return this.padT + this.h - (this.h * (v - min)) / (max - min);
  }

  private x(i: number): number {
    const n = this.days().length;
    return this.padL + (n > 1 ? (this.w * i) / (n - 1) : this.w / 2);
  }

  readonly mainPoints = computed(() => {
    const values = this.mode() === 'profit' ? this.profits() : this.totals();
    return values.map((v, i) => `${this.x(i).toFixed(1)},${this.y(v).toFixed(1)}`).join(' ');
  });
  readonly cashPoints = computed(() => this.cashes().map((v, i) => `${this.x(i).toFixed(1)},${this.y(v).toFixed(1)}`).join(' '));

  readonly lastPoint = computed(() => {
    const values = this.mode() === 'profit' ? this.profits() : this.totals();
    const n = values.length;
    const v = values[n - 1] ?? 0;
    return { x: this.x(Math.max(0, n - 1)), y: this.y(v) };
  });

  readonly grid = computed(() => {
    const { min, max } = this.bounds();
    const n = 4;
    return Array.from({ length: n + 1 }, (_, g) => {
      const y = this.padT + (this.h * g) / n;
      const val = max - ((max - min) * g) / n;
      return { y, label: this.fmt(val, 0) };
    });
  });

  readonly xLabels = computed(() => {
    const days = this.days();
    const n = days.length;
    if (n === 0) return [];
    const idxs = Array.from(new Set([0, Math.floor(n / 2), n - 1])).sort((a, b) => a - b);
    return idxs.map((i) => ({
      x: this.x(i),
      label: this.fmtDate(days[i].date),
      anchor: i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle',
    }));
  });

  private fmt(v: number, decimals: number): string {
    const s = v.toLocaleString('es-ES', { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
    return s;
  }

  private fmtDate(iso: string): string {
    const [y, m, d] = iso.split('-');
    return `${d}/${m}/${y}`;
  }
}
