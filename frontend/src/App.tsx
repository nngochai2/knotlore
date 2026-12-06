import { lazy, Suspense } from "react";
import { Navigate, Route, BrowserRouter, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TopNav } from "@/components/nav";
import { Toaster } from "@/components/ui/toaster";
import { ConfirmDialogProvider } from "@/components/confirm-dialog";
import { Ingest } from "@/pages/Ingest";
// Lazy: the Rules page brings Cytoscape and react-jsonschema-form, which no
// other page needs (ADR-0042).
const Rules = lazy(() => import("@/pages/Rules").then((m) => ({ default: m.Rules })));
import { Graph } from "@/pages/Graph";
import { Instances } from "@/pages/Instances";
import { InstanceDetail } from "@/pages/InstanceDetail";
import { Plugins } from "@/pages/Plugins";

// One shared QueryClientProvider at the app root (ADR-0015) — every page's
// server state, including job-status polling, goes through this client.
const queryClient = new QueryClient();

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ConfirmDialogProvider>
        <BrowserRouter>
          {/* Desktop-only persistent top nav (ADR-0013), tabs per ADR-0026 and ADR-0033 */}
          <TopNav />
          <main className="mx-auto max-w-[1180px] px-6 pt-5">
            <Routes>
              <Route path="/" element={<Navigate to="/ingest" replace />} />
              <Route path="/ingest" element={<Ingest />} />
              <Route
                path="/rules/:configId?"
                element={
                  <Suspense fallback={null}>
                    <Rules />
                  </Suspense>
                }
              />
              <Route path="/graph" element={<Graph />} />
              <Route path="/instances" element={<Instances />} />
              <Route path="/instances/:id" element={<InstanceDetail />} />
              <Route path="/plugins" element={<Plugins />} />
            </Routes>
          </main>
        </BrowserRouter>
        <Toaster />
      </ConfirmDialogProvider>
    </QueryClientProvider>
  );
}

export default App;
