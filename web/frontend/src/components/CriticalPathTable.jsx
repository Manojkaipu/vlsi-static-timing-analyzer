import { useDispatch, useSelector } from "react-redux";
import { selectNet, selectSelectedNet } from "../features/analysis/analysisSlice";
import { edgeArrow, fmtPs } from "../format";

export default function CriticalPathTable({ analysis }) {
  const dispatch = useDispatch();
  const selected = useSelector(selectSelectedNet);
  const path = analysis.critical_path;
  const liberty = analysis.engine === "liberty";
  const maxIncr = Math.max(...path.map((s) => s.incr_ps || 0), 1);
  const total = analysis.summary.circuit_delay_ps;

  return (
    <>
      <h2>Critical path</h2>
      <p className="muted path-labels">{analysis.summary.critical_path_labels.join(" → ")}</p>
      <div className="table-wrap">
        <table className="data">
          <thead>
            <tr>
              <th className="num">#</th>
              <th>Net</th>
              <th>Cell</th>
              {liberty && <th>Pin</th>}
              {liberty && <th>Edge</th>}
              <th>Stage delay (ps)</th>
              <th className="num">Arrival (ps)</th>
              <th className="num">Slew (ps)</th>
              {liberty && <th className="num">Load (fF)</th>}
              <th className="num">Fanout</th>
            </tr>
          </thead>
          <tbody>
            {path.map((s, i) => (
              <tr
                key={`${s.net}-${i}`}
                className={`clickable ${s.net === selected ? "selected" : ""}`}
                onClick={() => dispatch(selectNet(s.net))}
              >
                <td className="num muted">{i}</td>
                <td><code>{s.net}</code></td>
                <td>{s.cell}{s.scale && s.scale !== 1 ? <span className="muted"> ×{s.scale}</span> : null}</td>
                {liberty && <td>{s.input_pin || "—"}</td>}
                {liberty && <td>{edgeArrow(s.transition)} {s.transition}</td>}
                <td>
                  <div className="bar-cell" title={`${((100 * s.incr_ps) / total).toFixed(1)}% of path delay`}>
                    <span className="track">
                      <span className="bar" style={{ width: `${(100 * s.incr_ps) / maxIncr}%` }} />
                    </span>
                    <span className="num">{fmtPs(s.incr_ps)}</span>
                  </div>
                </td>
                <td className="num">{fmtPs(s.arrival_ps)}</td>
                <td className="num">{fmtPs(s.slew_ps)}</td>
                {liberty && <td className="num">{s.load_ff?.toFixed(2)}</td>}
                <td className="num">{s.fanout}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
