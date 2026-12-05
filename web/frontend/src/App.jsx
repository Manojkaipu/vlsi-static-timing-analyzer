import { useEffect } from "react";
import { useDispatch, useSelector } from "react-redux";
import {
  clearError,
  loadAnalysis,
  loadExamples,
  loadHistory,
  selectCurrent,
} from "./features/analysis/analysisSlice";
import UploadPanel from "./components/UploadPanel";
import SummaryCards from "./components/SummaryCards";
import TimingGraph from "./components/TimingGraph";
import CriticalPathTable from "./components/CriticalPathTable";
import ExplainPanel from "./components/ExplainPanel";
import NetTable from "./components/NetTable";
import NodeDetails from "./components/NodeDetails";

const HASH_RE = /^#\/a\/([0-9a-f-]{36})$/;

export default function App() {
  const dispatch = useDispatch();
  const analysis = useSelector(selectCurrent);
  const { status, error } = useSelector((s) => s.analysis);

  useEffect(() => {
    dispatch(loadExamples());
    dispatch(loadHistory());
    const match = window.location.hash.match(HASH_RE);
    if (match) dispatch(loadAnalysis(match[1]));
  }, [dispatch]);

  // keep the current analysis in the URL so a reload or shared link reopens it
  useEffect(() => {
    if (analysis) window.history.replaceState(null, "", `#/a/${analysis.id}`);
  }, [analysis]);

  return (
    <div className="app">
      <header className="topbar">
        <h1>
          vlsi-sta <span>timing explorer</span>
        </h1>
        <p className="muted">
          Static timing analysis of ISCAS-85 netlists with Liberty NLDM libraries
        </p>
      </header>

      <div className="layout">
        <aside className="sidebar">
          <UploadPanel />
        </aside>

        <main className="main">
          {error && (
            <div className="alert" role="alert">
              <strong>Analysis failed.</strong> {error}
              <button className="link" onClick={() => dispatch(clearError())}>
                Dismiss
              </button>
            </div>
          )}
          {status === "loading" && <div className="loading">Running static timing analysis…</div>}
          {!analysis && status !== "loading" && <EmptyState />}
          {analysis && (
            <>
              <SummaryCards analysis={analysis} />
              <section className="card">
                <TimingGraph analysis={analysis} />
              </section>
              <div className="split">
                <section className="card grow">
                  <CriticalPathTable analysis={analysis} />
                </section>
                <section className="card side">
                  <NodeDetails analysis={analysis} />
                </section>
              </div>
              <section className="card">
                <ExplainPanel analysis={analysis} />
              </section>
              <section className="card">
                <NetTable analysis={analysis} />
              </section>
            </>
          )}
        </main>
      </div>
    </div>
  );
}

function EmptyState() {
  return (
    <div className="empty card">
      <h2>Upload a netlist and a cell library</h2>
      <p className="muted">
        Use an ISCAS-85 <code>.bench</code> netlist and either a standard Liberty library (e.g.
        Nangate 45nm, <code>.lib</code> or <code>.lib.gz</code>, timed rise/fall) or the
        simplified NLDM format of <code>examples/sample.lib</code>. You can also pick one of the
        bundled examples on the left.
      </p>
    </div>
  );
}
