import { useMemo, useState } from "react";
import { useDispatch, useSelector } from "react-redux";
import { selectNet, selectSelectedNet } from "../features/analysis/analysisSlice";
import { fmtPs } from "../format";

const PAGE = 100;
const COLUMNS = [
  { key: "id", label: "Net" },
  { key: "cell", label: "Cell" },
  { key: "level", label: "Level", num: true },
  { key: "arrival_ps", label: "Arrival (ps)", num: true },
  { key: "slack_ps", label: "Slack (ps)", num: true },
  { key: "fanout", label: "Fanout", num: true },
];

/** Every net, sortable: the table view of the graph. */
export default function NetTable({ analysis }) {
  const dispatch = useDispatch();
  const selected = useSelector(selectSelectedNet);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState({ key: "slack_ps", dir: 1 });
  const [limit, setLimit] = useState(PAGE);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = q
      ? analysis.nodes.filter((n) => n.id.toLowerCase().includes(q) || n.cell.toLowerCase().includes(q))
      : analysis.nodes;
    const { key, dir } = sort;
    return [...filtered].sort((a, b) => {
      const x = a[key];
      const y = b[key];
      if (x == null) return 1;
      if (y == null) return -1;
      return (typeof x === "string" ? x.localeCompare(y, undefined, { numeric: true }) : x - y) * dir;
    });
  }, [analysis, query, sort]);

  const toggle = (key) => setSort((s) => ({ key, dir: s.key === key ? -s.dir : 1 }));

  return (
    <>
      <div className="table-head">
        <h2>All nets</h2>
        <input
          type="search"
          placeholder="Filter by net or cell…"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setLimit(PAGE);
          }}
        />
      </div>
      <div className="table-wrap tall">
        <table className="data">
          <thead>
            <tr>
              {COLUMNS.map((c) => (
                <th key={c.key} className={c.num ? "num" : ""} aria-sort={sort.key === c.key ? (sort.dir > 0 ? "ascending" : "descending") : "none"}>
                  <button className="th-sort" onClick={() => toggle(c.key)}>
                    {c.label} {sort.key === c.key ? (sort.dir > 0 ? "▲" : "▼") : ""}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, limit).map((n) => (
              <tr
                key={n.id}
                className={`clickable ${n.id === selected ? "selected" : ""}`}
                onClick={() => dispatch(selectNet(n.id))}
              >
                <td>
                  <code>{n.id}</code>
                  {n.critical && <span className="crit-tag">critical</span>}
                </td>
                <td>{n.cell}</td>
                <td className="num">{n.level}</td>
                <td className="num">{fmtPs(n.arrival_ps)}</td>
                <td className="num">{fmtPs(n.slack_ps)}</td>
                <td className="num">{n.fanout}{n.is_output ? " + PO" : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted">
        Showing {Math.min(limit, rows.length)} of {rows.length} nets.{" "}
        {rows.length > limit && (
          <button className="link" onClick={() => setLimit((l) => l + PAGE * 5)}>
            Show more
          </button>
        )}
      </p>
    </>
  );
}
