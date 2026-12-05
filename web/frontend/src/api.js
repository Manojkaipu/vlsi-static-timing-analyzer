async function request(path, options = {}) {
  const response = await fetch(`/api${path}`, options);
  const isJson = response.headers.get("content-type")?.includes("application/json");
  const body = isJson ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = isJson ? body.detail || JSON.stringify(body) : body.slice(0, 300);
    throw new Error(detail || `${response.status} ${response.statusText}`);
  }
  return body;
}

export const api = {
  examples: () => request("/examples/"),
  history: () => request("/analyses/"),
  analysis: (id) => request(`/analyses/${id}/`),
  // form: FormData with netlist|netlist_example, library|library_example, mapping
  analyze: (form) => request("/analyses/", { method: "POST", body: form }),
  explain: (id, refresh = false) =>
    request(`/analyses/${id}/explain/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh }),
    }),
  reportUrl: (id) => `/api/analyses/${id}/report.txt`,
};
