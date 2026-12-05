import { createAsyncThunk, createSlice } from "@reduxjs/toolkit";
import { api } from "../../api";

export const loadExamples = createAsyncThunk("analysis/loadExamples", () => api.examples());
export const loadHistory = createAsyncThunk("analysis/loadHistory", () => api.history());
export const loadAnalysis = createAsyncThunk("analysis/load", (id) => api.analysis(id));

export const runAnalysis = createAsyncThunk("analysis/run", async (form, { dispatch }) => {
  const result = await api.analyze(form);
  dispatch(loadHistory());
  return result;
});

export const explainPath = createAsyncThunk(
  "analysis/explain",
  ({ id, refresh = false }) => api.explain(id, refresh),
  {
    // one LLM request at a time
    condition: (_, { getState }) => getState().analysis.explain.status !== "loading",
  },
);

const idleExplain = { status: "idle", text: null, model: null, cached: false, error: null };

const slice = createSlice({
  name: "analysis",
  initialState: {
    examples: { netlists: [], libraries: [] },
    history: [],
    current: null, // the analysis JSON from the API
    status: "idle", // idle | loading | failed
    error: null,
    selectedNet: null,
    explain: idleExplain,
  },
  reducers: {
    selectNet(state, action) {
      state.selectedNet = action.payload;
    },
    clearError(state) {
      state.error = null;
    },
  },
  extraReducers: (builder) => {
    const startLoading = (state) => {
      state.status = "loading";
      state.error = null;
    };
    const fail = (state, action) => {
      state.status = "failed";
      state.error = action.error.message;
    };
    const setCurrent = (state, action) => {
      const a = action.payload;
      state.current = a;
      state.status = "idle";
      state.selectedNet = null;
      state.explain = a.explanation
        ? { ...idleExplain, status: "done", text: a.explanation, model: a.explanation_model, cached: true }
        : idleExplain;
    };

    builder
      .addCase(loadExamples.fulfilled, (state, action) => {
        state.examples = action.payload;
      })
      .addCase(loadHistory.fulfilled, (state, action) => {
        state.history = action.payload;
      })
      .addCase(runAnalysis.pending, startLoading)
      .addCase(runAnalysis.fulfilled, setCurrent)
      .addCase(runAnalysis.rejected, fail)
      .addCase(loadAnalysis.pending, startLoading)
      .addCase(loadAnalysis.fulfilled, setCurrent)
      .addCase(loadAnalysis.rejected, fail)
      .addCase(explainPath.pending, (state) => {
        state.explain = { ...state.explain, status: "loading", error: null };
      })
      .addCase(explainPath.fulfilled, (state, action) => {
        const { explanation, model, cached } = action.payload;
        state.explain = { status: "done", text: explanation, model, cached, error: null };
      })
      .addCase(explainPath.rejected, (state, action) => {
        state.explain = { ...state.explain, status: state.explain.text ? "done" : "idle", error: action.error.message };
      });
  },
});

export const { selectNet, clearError } = slice.actions;
export default slice.reducer;

// --- selectors --------------------------------------------------------------

export const selectCurrent = (state) => state.analysis.current;
export const selectSelectedNet = (state) => state.analysis.selectedNet;
