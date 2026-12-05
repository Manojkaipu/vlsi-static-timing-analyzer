import { useMemo } from "react";
import { useDispatch, useSelector } from "react-redux";
import { selectNet, selectSelectedNet } from "../features/analysis/analysisSlice";
import { fmtPs } from "../format";

export default function NodeDetails({ analysis }) {
  const dispatch = useDispatch();
  const selected = useSelector(selectSelectedNet);
  const { byId, fanin, fanout } = useMemo(() => {
    const fi = new Map();
    const fo = new Map();
    for (const e of analysis.edges) {
      (fi.get(e.target) || fi.set(e.target, []).get(e.target)).push(e);
      (fo.get(e.source) || fo.set(e.source, []).get(e.source)).push(e);
    }
    return { byId: new Map(analysis.nodes.map((n) => [n.id, n])), fanin: fi, fanout: fo };
  }, [analysis]);

  const n = selected && byId.get(selected);
  if (!n) {
    return (
      <>
        <h2>Net details</h2>
        <p className="muted">Select a node in the graph or a row in a table.</p>
      </>
    );
  }

  const liberty = analysis.engine === "liberty";
  const link = (id, extra) => (
    <li key={id + (extra || "")}>
      <button className="link" onClick={() => dispatch(selectNet(id))}>
        <code>{id}</code>
      </button>{" "}
      <span className="muted">{byId.get(id)?.cell}{extra ? ` · pin ${extra}` : ""}</span>
      {byId.get(id)?.critical && <span className="crit-tag">critical</span>}
    </li>
  );

  return (
    <>
      <h2>
        Net <code>{n.id}</code>
      </h2>
      <p className="muted">
        {n.kind === "input" ? "Primary input" : `Driven by ${n.cell}`}
        {n.gate && n.gate !== n.id ? ` (part of .bench gate ${n.gate})` : ""}
        {n.is_output ? " · primary output" : ""}
      </p>
      {n.critical && <p className="crit-tag block">● On the critical path</p>}
      <dl className="kv">
        {liberty ? (
          <>
            <dt>Arrival ↑ / ↓</dt><dd>{fmtPs(n.arrival_rise_ps)} / {fmtPs(n.arrival_fall_ps)} ps</dd>
            <dt>Slew ↑ / ↓</dt><dd>{fmtPs(n.slew_rise_ps)} / {fmtPs(n.slew_fall_ps)} ps</dd>
            <dt>Load ↑ / ↓</dt><dd>{n.load_rise_ff.toFixed(3)} / {n.load_fall_ff.toFixed(3)} fF</dd>
          </>
        ) : (
          <>
            <dt>Arrival</dt><dd>{fmtPs(n.arrival_ps)} ps</dd>
            <dt>Slew</dt><dd>{fmtPs(n.slew_ps)} ps</dd>
          </>
        )}
        <dt>Slack</dt><dd>{fmtPs(n.slack_ps)} ps</dd>
        <dt>Logic level</dt><dd>{n.level}</dd>
      </dl>
      {(fanin.get(n.id) || []).length > 0 && (
        <>
          <h3>Fanin</h3>
          <ul className="links">{fanin.get(n.id).map((e) => link(e.source, e.pin))}</ul>
        </>
      )}
      {(fanout.get(n.id) || []).length > 0 && (
        <>
          <h3>Fanout ({fanout.get(n.id).length})</h3>
          <ul className="links">{fanout.get(n.id).map((e) => link(e.target, e.pin))}</ul>
        </>
      )}
    </>
  );
}
