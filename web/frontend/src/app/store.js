import { configureStore } from "@reduxjs/toolkit";
import analysisReducer from "../features/analysis/analysisSlice";

export const store = configureStore({
  reducer: { analysis: analysisReducer },
  // analysis payloads for large circuits are big plain JSON; skip the dev-only deep checks
  middleware: (getDefault) =>
    getDefault({ immutableCheck: false, serializableCheck: false }),
});
