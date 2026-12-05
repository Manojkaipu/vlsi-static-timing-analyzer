import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useDispatch, useSelector } from "react-redux";
import { selectNet, selectSelectedNet } from "../features/analysis/analysisSlice";
import { CRITICAL, fmtPs, slackScale, useColorScheme } from "../format";

const COL = 120; // horizontal distance between logic levels
const ROW = 24; // vertical distance between nodes in the busiest level
const PAD = 40;
const R = 6;
const ASPECT = 1.9; // canvas width / height

/** Place nodes in columns by logic level; order each column by the mean position of
 *  its fanins (one barycenter sweep) so wires mostly run left to right without tangling. */
function layout(analysis) {
  const preds = new Map(analysis.nodes.map((n) => [n.id, []]));
  for (const e of analysis.edges) preds.get(e.target).push(e.source);

  const levels = [];
  for (const n of analysis.nodes) (levels[n.level] ||= []).push(n);
  const rank = new Map();
  levels.forEach((col, L) => {
    if (L > 0) {
      const key = (n) => {
        const p = preds.get(n.id);
        return p.length ? p.reduce((s, id) => s + rank.get(id), 0) / p.length : 0.5;
      };
      const keys = new Map(col.map((n) => [n.id, key(n)]));
      col.sort((a, b) => keys.get(a.id) - keys.get(b.id));
    }
    col.forEach((n, i) => rank.set(n.id, (i + 0.5) / col.length));
  });

  const tallest = Math.max(...levels.map((c) => c.length));
  const height = Math.max(320, tallest * ROW);
  // stretch columns so wide-but-shallow circuits still fill the (~2:1) canvas when fitted
  const gaps = Math.max(1, levels.length - 1);
  const col = Math.max(COL, (height * ASPECT) / gaps);
  const width = gaps * col;
  const pos = new Map();
  levels.forEach((nodes, L) =>
    nodes.forEach((n, i) => pos.set(n.id, { x: PAD + L * col, y: PAD + ((i + 0.5) * height) / nodes.length })),
  );
  return { pos, width: width + 2 * PAD, height: height + 2 * PAD };
}

const curve = (a, b) => {
  const dx = (b.x - a.x) / 2;
  return `M${a.x},${a.y}C${a.x + dx},${a.y} ${b.x - dx},${b.y} ${b.x},${b.y}`;
};

export default function TimingGraph({ analysis }) {
  const dispatch = useDispatch();
  const selected = useSelector(selectSelectedNet);
  const mode = useColorScheme();
  const svgRef = useRef(null);
  const wrapRef = useRef(null);
  const drag = useRef(null);
  const [hover, setHover] = useState(null);

  const { pos, width, height } = useMemo(() => layout(analysis), [analysis]);
  const scale = useMemo(() => slackScale(analysis.nodes, mode), [analysis, mode]);
  const fit = useMemo(() => ({ x: 0, y: 0, w: width, h: height }), [width, height]);
  const [view, setView] = useState(fit);
  useEffect(() => setView(fit), [fit]);

  // canvas size in screen px, to keep markers and labels a constant on-screen size
  const [box, setBox] = useState({ w: 1000, h: 560 });
  useEffect(() => {
    const el = wrapRef.current;
    const ro = new ResizeObserver(([entry]) =>
      setBox({ w: entry.contentRect.width || 1, h: entry.contentRect.height || 1 }),
    );
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const { normalPath, criticalPath, selectedPath } = useMemo(() => {
    const normal = [];
    const critical = [];
    const sel = [];
    for (const e of analysis.edges) {
      const d = curve(pos.get(e.source), pos.get(e.target));
      if (e.critical) critical.push(d);
      else if (selected && (e.source === selected || e.target === selected)) sel.push(d);
      else normal.push(d);
    }
    return { normalPath: normal.join(""), criticalPath: critical.join(""), selectedPath: sel.join("") };
  }, [analysis, pos, selected]);

  // draw critical nodes last so they sit on top
  const ordered = useMemo(
    () => [...analysis.nodes.filter((n) => !n.critical), ...analysis.nodes.filter((n) => n.critical)],
    [analysis],
  );
  const byId = useMemo(() => new Map(analysis.nodes.map((n) => [n.id, n])), [analysis]);

  // --- pan & zoom ------------------------------------------------------------
  const toSvg = useCallback((clientX, clientY) => {
    const svg = svgRef.current;
    const pt = svg.createSVGPoint();
    pt.x = clientX;
    pt.y = clientY;
    return pt.matrixTransform(svg.getScreenCTM().inverse());
  }, []);

  useEffect(() => {
    const svg = svgRef.current;
    const onWheel = (e) => {
      e.preventDefault();
      const p = toSvg(e.clientX, e.clientY);
      const k = Math.exp(e.deltaY * 0.0015);
      setView((v) => {
        const w = Math.min(fit.w * 4, Math.max(80, v.w * k));
        const f = w / v.w;
        return { x: p.x - (p.x - v.x) * f, y: p.y - (p.y - v.y) * f, w, h: v.h * f };
      });
    };
    svg.addEventListener("wheel", onWheel, { passive: false });
    return () => svg.removeEventListener("wheel", onWheel);
  }, [toSvg, fit]);

  const onPointerDown = (e) => {
    if (e.button !== 0) return;
    // pointer capture retargets later events to the <svg>, so note the node now
    const net = e.target.closest?.("[data-net]")?.getAttribute("data-net") ?? null;
    drag.current = { x: e.clientX, y: e.clientY, view, moved: false, net };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onPointerMove = (e) => {
    const d = drag.current;
    if (!d) return;
    const unit = 1 / svgRef.current.getScreenCTM().a;
    const dx = (e.clientX - d.x) * unit;
    const dy = (e.clientY - d.y) * unit;
    if (Math.abs(dx) + Math.abs(dy) > 2) d.moved = true;
    setView({ ...d.view, x: d.view.x - dx, y: d.view.y - dy });
  };
  const onPointerUp = () => {
    const d = drag.current;
    drag.current = null;
    if (d && !d.moved) dispatch(selectNet(d.net));
  };

  // bring a node selected elsewhere (tables) into view
  useEffect(() => {
    const p = selected && pos.get(selected);
    if (!p) return;
    setView((v) =>
      p.x < v.x || p.x > v.x + v.w || p.y < v.y || p.y > v.y + v.h
        ? { ...v, x: p.x - v.w / 2, y: p.y - v.h / 2 }
        : v,
    );
  }, [selected, pos]);

  const zoomToPath = () => {
    const pts = analysis.critical_path.map((s) => pos.get(s.net));
    const xs = pts.map((p) => p.x);
    const ys = pts.map((p) => p.y);
    const x0 = Math.min(...xs) - PAD;
    const y0 = Math.min(...ys) - PAD;
    const w = Math.max(...xs) - x0 + PAD;
    const h = Math.max(...ys) - y0 + PAD;
    setView({ x: x0, y: y0, w, h });
  };

  const showHover = (n, e) => {
    const rect = wrapRef.current.getBoundingClientRect();
    setHover({ n, x: e.clientX - rect.left, y: e.clientY - rect.top });
  };

  // svg units per screen px (viewBox uses "meet", so the larger ratio wins)
  const unit = Math.max(view.w / box.w, view.h / box.h);
  // shrink markers when rows are packed tighter than ~16 px on screen
  const shrink = Math.min(1, Math.max(0.45, ROW / unit / 16));
  const k = unit * shrink;
  const labelSize = 11 / shrink;
  const showLabels = analysis.nodes.length <= 60;

  return (
    <div className="graph">
      <div className="graph-head">
        <div>
          <h2>Timing graph</h2>
          <p className="muted">
            Columns are logic levels, inputs on the left. Scroll to zoom, drag to pan, click a
            node for details.
          </p>
        </div>
        <div className="graph-actions">
          <button onClick={zoomToPath}>Zoom to critical path</button>
          <button onClick={() => setView(fit)}>Fit</button>
        </div>
      </div>

      <Legend scale={scale} />

      <div className="graph-canvas" ref={wrapRef}>
        <svg
          ref={svgRef}
          viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
          role="img"
          aria-label={`Timing graph of ${analysis.circuit} with the critical path highlighted`}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerLeave={() => setHover(null)}
        >
          <path d={normalPath} className="edge" vectorEffect="non-scaling-stroke" />
          <path d={selectedPath} className="edge selected" vectorEffect="non-scaling-stroke" />
          <path d={criticalPath} className="edge critical" vectorEffect="non-scaling-stroke" />
          {ordered.map((n) => {
            const p = pos.get(n.id);
            const fill = n.critical ? CRITICAL : scale.color(n.slack_ps);
            const isSel = n.id === selected;
            return (
              <g
                key={n.id}
                data-net={n.id}
                className={`node ${isSel ? "selected" : ""}`}
                transform={`translate(${p.x},${p.y}) scale(${k})`}
                onPointerEnter={(e) => showHover(n, e)}
                onPointerMove={(e) => showHover(n, e)}
                onPointerLeave={() => setHover(null)}
              >
                {n.is_output && <circle r={R + 3.5} className="output-ring" />}
                {n.kind === "input" ? (
                  <rect x={-R} y={-R} width={2 * R} height={2 * R} rx={2} fill={fill} className="mark" />
                ) : (
                  <circle r={R} fill={fill} className="mark" />
                )}
                {isSel && <circle r={R + 6} className="select-ring" />}
                {(n.critical || isSel || showLabels) && (
                  <text y={-R - 5} fontSize={labelSize} className={n.critical ? "label strong" : "label"}>
                    {n.kind === "input" ? n.id : n.cell}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
        {hover && <Tooltip node={hover.n} x={hover.x} y={hover.y} byId={byId} bounds={box} />}
      </div>
    </div>
  );
}

function Legend({ scale }) {
  return (
    <div className="legend" aria-label="Legend">
      <span className="legend-item">
        <svg width="34" height="12" aria-hidden>
          <line x1="2" y1="6" x2="32" y2="6" stroke={CRITICAL} strokeWidth="3" strokeLinecap="round" />
        </svg>
        Critical path
      </span>
      <span className="legend-item">
        <svg width="12" height="12" aria-hidden><rect x="1" y="1" width="10" height="10" rx="2" className="legend-shape" /></svg>
        Primary input
      </span>
      <span className="legend-item">
        <svg width="12" height="12" aria-hidden><circle cx="6" cy="6" r="5" className="legend-shape" /></svg>
        Cell
      </span>
      <span className="legend-item">
        <svg width="18" height="18" aria-hidden>
          <circle cx="9" cy="9" r="8" className="output-ring" />
          <circle cx="9" cy="9" r="5" className="legend-shape" />
        </svg>
        Drives a primary output
      </span>
      <span className="legend-item ramp">
        <span className="muted">Slack</span>
        <span className="num muted">{fmtPs(scale.max, 0)} ps</span>
        <span className="ramp-bar">
          {scale.stops.map((s) => (
            <span key={s.color} style={{ background: s.color }} title={`${fmtPs(s.from, 1)}–${fmtPs(s.to, 1)} ps`} />
          ))}
        </span>
        <span className="num muted">{fmtPs(scale.min, 0)} ps</span>
      </span>
    </div>
  );
}

function Tooltip({ node: n, x, y, byId, bounds }) {
  const liberty = n.arrival_rise_ps !== undefined;
  return (
    <div
      className="tooltip"
      style={{
        ...(x > bounds.w - 260 ? { right: bounds.w - x + 14 } : { left: x + 14 }),
        ...(y > bounds.h - 190 ? { bottom: bounds.h - y + 14 } : { top: y + 14 }),
      }}
    >
      <div className="tt-title">
        {n.kind === "input" ? "Primary input" : n.cell} <span className="muted">net {n.id}</span>
      </div>
      {n.gate && n.gate !== n.id && byId.has(n.gate) && (
        <div className="muted">part of gate {n.gate}</div>
      )}
      <table>
        <tbody>
          {liberty ? (
            <>
              <tr><th>Arrival ↑ / ↓</th><td>{fmtPs(n.arrival_rise_ps)} / {fmtPs(n.arrival_fall_ps)} ps</td></tr>
              <tr><th>Slew ↑ / ↓</th><td>{fmtPs(n.slew_rise_ps)} / {fmtPs(n.slew_fall_ps)} ps</td></tr>
              <tr><th>Load ↑ / ↓</th><td>{n.load_rise_ff.toFixed(2)} / {n.load_fall_ff.toFixed(2)} fF</td></tr>
            </>
          ) : (
            <>
              <tr><th>Arrival</th><td>{fmtPs(n.arrival_ps)} ps</td></tr>
              <tr><th>Slew</th><td>{fmtPs(n.slew_ps)} ps</td></tr>
            </>
          )}
          <tr><th>Slack</th><td>{fmtPs(n.slack_ps)} ps</td></tr>
          <tr><th>Fanout</th><td>{n.fanout}{n.is_output ? " + output" : ""}</td></tr>
        </tbody>
      </table>
      {n.critical && <div className="tt-critical">● On the critical path</div>}
    </div>
  );
}
