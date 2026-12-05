# vlsi-sta web UI

A small web front end for the `vlsi_sta` engine: upload an ISCAS-85 `.bench` netlist and a
cell library, see every net's arrival time and slack with the critical path highlighted on a
timing graph, and ask an LLM (Claude) to explain the critical path.

```
web/
├── backend/    Django + Django REST Framework API (wraps vlsi_sta, no engine changes)
└── frontend/   React + Redux Toolkit single-page app (Vite)
```

## Running it

You need Python 3.10+ and Node.js 18+.

**Backend** (port 8000):

```console
cd web/backend
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
set ANTHROPIC_API_KEY=sk-ant-...   # macOS/Linux: export ANTHROPIC_API_KEY=...
python manage.py runserver
```

> **Windows + OneDrive:** the `anthropic` package has very long file names. If `pip install`
> fails with "No such file or directory" under a deep path such as OneDrive, either
> [enable long paths](https://pip.pypa.io/warnings/enable-long-paths) or create the venv
> somewhere short, e.g. `python -m venv C:\venvs\vlsi-sta-web`.

**Frontend** (port 5173, proxies `/api` to the backend):

```console
cd web/frontend
npm install
npm run dev
```

Open http://localhost:5173. To try the Nangate 45nm library from the bundled examples, download it
once with `python benchmarks/common.py` (from the repository root); it then shows up in
the library picker.

## What you get

- **Upload or pick an example.** Netlists: any `.bench` file, or the bundled `examples/` and
  ISCAS-85 circuits. Libraries: standard Liberty (`.lib` / `.lib.gz`, timed rise/fall
  with technology mapping) or the simplified NLDM format of `examples/sample.lib`. The engine
  is picked from the library format, like the CLI does.
- **Summary**: circuit delay, worst slack, critical path length, cell count, plus a download
  of vlsi_sta's full text report.
- **Timing graph**: nets in columns by logic level. Node color is slack (darker = less slack),
  the critical path is drawn in red, outputs are ringed. Scroll to zoom, drag to pan, hover for
  arrival/slew/load/slack, click for details. Handles the largest ISCAS-85 circuit
  (c7552, ~3.8k nets).
- **Critical path table**: stage by stage, with input pin, rise/fall edge, stage delay bars,
  arrival, slew, load and fanout.
- **Explain this path**: sends a compact critical-path report to Claude and renders the
  answer (Markdown). The report has the stage table and the ten nearest-to-critical nets.
  The answer covers which stages dominate and why, and ranked fixes. Explanations are saved
  per analysis, so asking again is free; **Regenerate** makes a new request.
- **All nets table**: sortable and filterable; the table view of the graph.

## API

| Method & path | Body | Returns |
|---|---|---|
| `GET /api/examples/` | | bundled netlist and library ids |
| `POST /api/analyses/` | multipart: `netlist` file or `netlist_example`, `library` file or `library_example`, `mapping` (`exact`/`shortcut`) | the analysis (summary, nodes, edges, critical path) |
| `GET /api/analyses/` | | the 20 most recent analyses |
| `GET /api/analyses/<id>/` | | one analysis |
| `GET /api/analyses/<id>/report.txt` | | vlsi_sta's full plain-text timing report |
| `POST /api/analyses/<id>/explain/` | JSON `{"refresh": false}` | `{explanation, model, cached}` |

Times are in ps, loads in fF. Slack is `null` for a net that reaches no primary output.

## LLM configuration

| Variable | Default | |
|---|---|---|
| `ANTHROPIC_API_KEY` | | required for "Explain this path" (an `ant auth login` profile also works) |

Variables can also go in `web/backend/.env`, one `NAME=value` per line. It is git-ignored, and real
environment variables take precedence.
| `STA_EXPLAIN_MODEL` | `claude-opus-5-5` | any Claude model id |
| `STA_EXPLAIN_EFFORT` | `medium` | `low` / `medium` / `high` / `xhigh` / `max` |

Requests use the server-side refusal fallback (`fallbacks: "default"`) on models that support
it. Without credentials the rest of the app works and the explain button shows a clear error.

## Tests

```console
cd web/backend
python manage.py test timing_api
```

The tests cover uploads, bundled examples, error messages, critical-path flags, the Nangate
c432 result (783.352 ps, the same as OpenSTA; skipped if the library isn't downloaded) and
the explain endpoint with the Claude client mocked.

## Notes

This is a local development tool: there is no authentication, Django runs with `DEBUG=1` by
default, and anyone who can reach the backend can spend LLM credits. Set
`DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0` and `DJANGO_ALLOWED_HOSTS`, and put auth in front of it,
before exposing it anywhere.
