import { api } from "../api";
import { fmtPs } from "../format";

export default function SummaryCards({ analysis }) {
  const s = analysis.summary;
  const stages = analysis.critical_path.length - 1;
  return (
    <section className="summary">
      <div className="card hero">
        <div className="label">Circuit delay</div>
        <div className="hero-value">
          {fmtPs(s.circuit_delay_ps, 3)} <span>ps</span>
        </div>
        <div className="muted">
          {analysis.circuit} · {analysis.library}
          {analysis.engine === "liberty" ? ` · ${analysis.mapping} mapping · rise/fall` : " · single-edge NLDM"}
        </div>
      </div>
      <Stat label="Worst slack" value={`${fmtPs(s.worst_slack_ps, 3)} ps`}
        note={`required = 1.1 × delay = ${fmtPs(s.required_ps, 1)} ps`} />
      <Stat label="Critical path" value={`${stages} stages`} note={`logic depth ${s.depth}`} />
      <Stat label="Cells" value={s.cells.toLocaleString()}
        note={`${s.gates} gates · ${s.inputs} in · ${s.outputs} out`} />
      <a className="card stat download" href={api.reportUrl(analysis.id)}>
        <div className="label">Full report</div>
        <div className="stat-value">Download .txt</div>
        <div className="muted">per-net arrival, slew and slack</div>
      </a>
    </section>
  );
}

function Stat({ label, value, note }) {
  return (
    <div className="card stat">
      <div className="label">{label}</div>
      <div className="stat-value">{value}</div>
      <div className="muted">{note}</div>
    </div>
  );
}
