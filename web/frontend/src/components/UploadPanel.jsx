import { useState } from "react";
import { useDispatch, useSelector } from "react-redux";
import { loadAnalysis, runAnalysis } from "../features/analysis/analysisSlice";

function FileOrExample({ label, accept, hint, examples, file, setFile, example, setExample }) {
  const [dragging, setDragging] = useState(false);
  return (
    <fieldset className="field">
      <legend>{label}</legend>
      <label
        className={`drop ${dragging ? "dragging" : ""} ${file ? "has-file" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0]);
        }}
      >
        <input type="file" accept={accept} onChange={(e) => setFile(e.target.files[0] || null)} />
        {file ? (
          <span>
            <strong>{file.name}</strong> · {(file.size / 1024).toFixed(1)} KB
          </span>
        ) : (
          <span>
            Drop a file or <u>browse</u>
            <small className="muted">{hint}</small>
          </span>
        )}
      </label>
      {file && (
        <button type="button" className="link" onClick={() => setFile(null)}>
          Clear file
        </button>
      )}
      <select
        value={example}
        disabled={!!file}
        onChange={(e) => setExample(e.target.value)}
        aria-label={`${label} example`}
      >
        <option value="">…or choose a bundled example</option>
        {examples.map((name) => (
          <option key={name} value={name}>
            {name}
          </option>
        ))}
      </select>
    </fieldset>
  );
}

export default function UploadPanel() {
  const dispatch = useDispatch();
  const { examples, history, status, current } = useSelector((s) => s.analysis);
  const [netlist, setNetlist] = useState(null);
  const [library, setLibrary] = useState(null);
  const [netlistExample, setNetlistExample] = useState("examples/c17.bench");
  const [libraryExample, setLibraryExample] = useState("sample.lib");
  const [mapping, setMapping] = useState("exact");

  const ready = (netlist || netlistExample) && (library || libraryExample);

  const submit = (e) => {
    e.preventDefault();
    const form = new FormData();
    if (netlist) form.append("netlist", netlist);
    else form.append("netlist_example", netlistExample);
    if (library) form.append("library", library);
    else form.append("library_example", libraryExample);
    form.append("mapping", mapping);
    dispatch(runAnalysis(form));
  };

  return (
    <>
      <form className="card upload" onSubmit={submit}>
        <h2>Run analysis</h2>
        <FileOrExample
          label="Netlist"
          accept=".bench,.txt"
          hint="ISCAS-85 .bench"
          examples={examples.netlists}
          file={netlist}
          setFile={setNetlist}
          example={netlistExample}
          setExample={setNetlistExample}
        />
        <FileOrExample
          label="Cell library"
          accept=".lib,.gz,.liberty"
          hint="Liberty .lib / .lib.gz"
          examples={examples.libraries}
          file={library}
          setFile={setLibrary}
          example={libraryExample}
          setExample={setLibraryExample}
        />
        <fieldset className="field">
          <legend>Technology mapping</legend>
          <select value={mapping} onChange={(e) => setMapping(e.target.value)}>
            <option value="exact">exact (n-input cells)</option>
            <option value="shortcut">shortcut (2-input, n/2 scaling)</option>
          </select>
          <small className="muted">Used with standard Liberty libraries only.</small>
        </fieldset>
        <button className="primary" type="submit" disabled={!ready || status === "loading"}>
          {status === "loading" ? "Analyzing…" : "Analyze timing"}
        </button>
      </form>

      {history.length > 0 && (
        <div className="card history">
          <h2>Recent runs</h2>
          <ul>
            {history.map((h) => (
              <li key={h.id}>
                <button
                  className={`history-item ${current?.id === h.id ? "active" : ""}`}
                  onClick={() => dispatch(loadAnalysis(h.id))}
                >
                  <span>
                    <strong>{h.circuit}</strong> · {h.library}
                    {h.mapping && h.mapping !== "exact" ? ` · ${h.mapping}` : ""}
                  </span>
                  <span className="num muted">{h.circuit_delay_ps?.toFixed(1)} ps</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}
