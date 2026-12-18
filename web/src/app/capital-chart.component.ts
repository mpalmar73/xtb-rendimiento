import { Component, computed, input, output, signal } from '@angular/core';
import { DayCapital } from './models';

/** Gráfico SVG reactivo de evolución de capital (sin librerías externas). */
@Component({
  selector: 'app-capital-chart',
  standalone: true,
  template: `
    @if (days().length === 0) {
      <p class="muted">Sin datos para graficar.</p>
    } @else {
      <div class="chart-wrap" (pointermove)="onPointerMove($event)" (pointerleave)="clearHover()"
           (click)="selectPoint($event)">
        <svg [attr.viewBox]="'0 0 ' + width + ' ' + height" class="chart" role="img"
             [attr.aria-label]="mode() === 'profit' ? 'Beneficio acumulado sin aportaciones ni retiradas' : 'Evolución diaria del capital'">
          <rect [attr.x]="padL" [attr.y]="padT" [attr.width]="w" [attr.height]="h" class="plot-bg" />
          @for (g of grid(); track g.y) {
            <line [attr.x1]="padL" [attr.y1]="g.y" [attr.x2]="padL + w" [attr.y2]="g.y" class="grid" />
            <text [attr.x]="padL - 8" [attr.y]="g.y + 4" class="axis-label" text-anchor="end">{{ g.label }}</text>
          }
          @if (mode() === 'capital') {
            @for (area of areaSegments(); track $index) {
              <polygon [attr.points]="area.points" [class.area-positive]="area.positive"
                       [class.area-negative]="!area.positive" />
            }
            <polyline [attr.points]="cashPoints()" class="line-cash" fill="none" />
            <polyline [attr.points]="contributedPoints()" class="line-contributed" fill="none" />
          } @else {
            <line [attr.x1]="padL" [attr.y1]="y(0)" [attr.x2]="padL + w" [attr.y2]="y(0)" class="baseline" />
          }
          <polyline [attr.points]="mainPoints()" [class.line-total]="mode() === 'capital'"
                    [class.line-profit]="mode() === 'profit'" fill="none" />
          <circle [attr.cx]="lastPoint().x" [attr.cy]="lastPoint().y" r="3.5"
                  [class.dot-total]="mode() === 'capital'" [class.dot-profit]="mode() === 'profit'" />
          @if (hoveredPoint(); as point) {
            <line [attr.x1]="point.x" [attr.y1]="padT" [attr.x2]="point.x" [attr.y2]="padT + h" class="hover-line" />
            <circle [attr.cx]="point.x" [attr.cy]="point.mainY" r="5"
                    [class.dot-total]="mode() === 'capital'" [class.dot-profit]="mode() === 'profit'" />
            @if (mode() === 'capital') {
              <circle [attr.cx]="point.x" [attr.cy]="point.cashY" r="4" class="dot-cash" />
              <circle [attr.cx]="point.x" [attr.cy]="point.contributedY" r="4" class="dot-contributed" />
            }
          }
          @for (xl of xLabels(); track xl.x) {
            <text [attr.x]="xl.x" [attr.y]="padT + h + 22" class="axis-label" [attr.text-anchor]="xl.anchor">{{ xl.label }}</text>
          }
        </svg>
        @if (hoveredPoint(); as point) {
          <div class="chart-tooltip" role="status" [style.left.px]="tooltipLeft()">
            <strong>{{ fmtDate(point.day.date) }}</strong>
            @if (mode() === 'capital') {
              <div><span class="tooltip-key key-total"></span>Capital total <b>{{ fmtMoney(point.day.total) }}</b></div>
              <div><span class="tooltip-key key-cash"></span>Efectivo <b>{{ fmtMoney(point.day.cash) }}</b></div>
              <div><span class="tooltip-key key-contributed"></span>Capital aportado neto <b>{{ fmtMoney(point.contributed) }}</b></div>
            } @else {
              <div><span class="tooltip-key key-profit"></span>Beneficio acumulado <b>{{ fmtMoney(point.value) }}</b></div>
            }
          </div>
        }
      </div>
      @if (mode() === 'capital') {
        <div class="legend">
          <span class="key key-total"></span> Capital total
          <span class="key key-cash"></span> Efectivo
          <span class="key key-contributed"></span> Capital aportado neto
          <span class="key key-positive"></span> Total por encima
          <span class="key key-negative"></span> Total por debajo
        </div>
      } @else {
        <div class="legend"><span class="key key-profit"></span> Beneficio acumulado</div>
      }
    }
  `,
  styles: [`
    .chart-wrap { position: relative; }
    .chart { width: 100%; height: auto; }
    .plot-bg { fill: transparent; }
    .grid { stroke: var(--grid, #334155); stroke-width: 1; }
    .baseline { stroke: var(--muted, #94a3b8); stroke-width: 1; stroke-dasharray: 4 4; }
    .hover-line { stroke: var(--muted, #94a3b8); stroke-width: 1; stroke-dasharray: 3 3; pointer-events: none; }
    .axis-label { fill: var(--muted, #94a3b8); font-size: 11px; }
    .area-positive { fill: var(--pos, #22c55e); fill-opacity: .2; }
    .area-negative { fill: var(--neg, #ef4444); fill-opacity: .2; }
    .line-total { stroke: var(--accent, #38bdf8); stroke-width: 2; }
    .line-cash { stroke: var(--cash, #a78bfa); stroke-width: 1.5; stroke-dasharray: 3 3; }
    .line-contributed { stroke: var(--muted, #94a3b8); stroke-width: 1.8; stroke-dasharray: 5 3; }
    .line-profit { stroke: var(--pos, #22c55e); stroke-width: 2; }
    .dot-total { fill: var(--accent, #38bdf8); }
    .dot-cash { fill: var(--cash, #a78bfa); }
    .dot-contributed { fill: var(--muted, #94a3b8); }
    .dot-profit { fill: var(--pos, #22c55e); }
    .legend { color: var(--muted, #94a3b8); font-size: .85rem; margin-top: 8px; display: flex; gap: 18px; flex-wrap: wrap; }
    .key { display: inline-block; width: 14px; height: 3px; margin-right: 6px; vertical-align: middle; }
    .key-total { background: var(--accent, #38bdf8); }
    .key-cash { background: var(--cash, #a78bfa); }
    .key-contributed { background: var(--muted, #94a3b8); }
    .key-profit { background: var(--pos, #22c55e); }
    .key-positive { background: var(--pos, #22c55e); height: 8px; }
    .key-negative { background: var(--neg, #ef4444); height: 8px; }
    .chart-tooltip {
      position: absolute; top: 12px; z-index: 1; width: min(240px, calc(100% - 16px));
      box-sizing: border-box; padding: 9px 11px; border: 1px solid var(--border, #334155);
      border-radius: 8px; background: var(--panel, #1e293b); color: var(--text, #e2e8f0);
      box-shadow: 0 4px 14px #0005; font-size: .78rem; pointer-events: none;
    }
    .chart-tooltip strong { display: block; margin-bottom: 5px; }
    .chart-tooltip div { display: flex; align-items: center; gap: 5px; margin-top: 3px; }
    .chart-tooltip b { margin-left: auto; white-space: nowrap; font-variant-numeric: tabular-nums; }
    .tooltip-key { flex: 0 0 10px; height: 3px; }
    .muted { color: var(--muted, #94a3b8); }
  `],
})
export class CapitalChartComponent {
  readonly days = input<DayCapital[]>([]);
  readonly currency = input<string>('EUR');
  readonly mode = input<'capital' | 'profit'>('capital');
  readonly daySelected = output<string>();
  readonly hoveredIndex = signal<number | null>(null);
  readonly tooltipLeft = signal(8);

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
  private readonly contributions = computed(() => {
    const days = this.days();
    if (days.length === 0) return [];
    let legacyContribution = days[0].total - days[0].net_inflow;
    return days.map((day, i) => {
      if (day.net_contributed !== undefined) return day.net_contributed;
      legacyContribution += day.net_inflow;
      return legacyContribution;
    });
  });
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
      : [...this.totals(), ...this.cashes(), ...this.contributions()];
    if (vals.length === 0) return { min: 0, max: 1 };
    let min = Math.min(...vals);
    let max = Math.max(...vals);
    if (max - min < 1e-9) max = min + 1;
    const span = max - min;
    return { min: min - span * 0.05, max: max + span * 0.05 };
  });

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
  readonly contributedPoints = computed(() => this.contributions().map((v, i) => `${this.x(i).toFixed(1)},${this.y(v).toFixed(1)}`).join(' '));

  readonly areaSegments = computed(() => {
    if (this.mode() !== 'capital') return [];
    const totals = this.totals();
    const contributions = this.contributions();
    const segments: { points: string; positive: boolean }[] = [];
    const point = (x: number, y: number) => `${x.toFixed(1)},${y.toFixed(1)}`;

    for (let i = 0; i < totals.length - 1; i++) {
      const x1 = this.x(i);
      const x2 = this.x(i + 1);
      const totalY1 = this.y(totals[i]);
      const totalY2 = this.y(totals[i + 1]);
      const contributionY1 = this.y(contributions[i]);
      const contributionY2 = this.y(contributions[i + 1]);
      const difference1 = totals[i] - contributions[i];
      const difference2 = totals[i + 1] - contributions[i + 1];

      if (difference1 * difference2 >= 0) {
        segments.push({
          points: [
            point(x1, totalY1), point(x2, totalY2),
            point(x2, contributionY2), point(x1, contributionY1),
          ].join(' '),
          positive: difference1 + difference2 >= 0,
        });
        continue;
      }

      const ratio = difference1 / (difference1 - difference2);
      const crossX = x1 + (x2 - x1) * ratio;
      const crossY = totalY1 + (totalY2 - totalY1) * ratio;
      segments.push({
        points: [point(x1, totalY1), point(crossX, crossY), point(x1, contributionY1)].join(' '),
        positive: difference1 >= 0,
      });
      segments.push({
        points: [point(crossX, crossY), point(x2, totalY2), point(x2, contributionY2)].join(' '),
        positive: difference2 >= 0,
      });
    }
    return segments;
  });

  readonly lastPoint = computed(() => {
    const values = this.mode() === 'profit' ? this.profits() : this.totals();
    const n = values.length;
    const v = values[n - 1] ?? 0;
    return { x: this.x(Math.max(0, n - 1)), y: this.y(v) };
  });

  readonly hoveredPoint = computed(() => {
    const index = this.hoveredIndex();
    const day = index === null ? undefined : this.days()[index];
    if (index === null || !day) return null;
    const value = this.mode() === 'profit' ? this.profits()[index] : day.total;
    return {
      day,
      value,
      x: this.x(index),
      mainY: this.y(value),
      cashY: this.y(day.cash),
      contributed: this.contributions()[index],
      contributedY: this.y(this.contributions()[index]),
    };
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

  private fmtMoney(v: number): string {
    return `${this.fmt(v, 2)} ${this.currency()}`;
  }

  private fmtDate(iso: string): string {
    const [y, m, d] = iso.split('-');
    return `${d}/${m}/${y}`;
  }

  onPointerMove(event: PointerEvent): void {
    this.updateHover(event);
  }

  selectPoint(event: MouseEvent): void {
    this.updateHover(event);
    const index = this.hoveredIndex();
    const day = index === null ? undefined : this.days()[index];
    if (day) this.daySelected.emit(day.date);
  }

  private updateHover(event: MouseEvent): void {
    const container = event.currentTarget as HTMLElement;
    const svg = container.querySelector('svg.chart');
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    const x = ((event.clientX - rect.left) / rect.width) * this.width;
    const y = ((event.clientY - rect.top) / rect.height) * this.height;
    if (x < this.padL || x > this.padL + this.w || y < this.padT || y > this.padT + this.h) {
      this.clearHover();
      return;
    }

    const count = this.days().length;
    const index = count === 1 ? 0 : Math.round(((x - this.padL) / this.w) * (count - 1));
    this.hoveredIndex.set(index);
    const containerRect = container.getBoundingClientRect();
    const cursorX = event.clientX - containerRect.left;
    this.tooltipLeft.set(Math.max(8, Math.min(cursorX - 120, containerRect.width - 248)));
  }

  clearHover(): void {
    this.hoveredIndex.set(null);
  }
}
