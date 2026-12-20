import { lazy, Suspense } from "react";
import { createBrowserRouter, isRouteErrorResponse, Link, Outlet, RouterProvider, useRouteError } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TopNav } from "@/components/nav";
import { Toaster } from "@/components/ui/toaster";
import { ConfirmDialogProvider } from "@/components/confirm-dialog";
import { Ingest } from "@/pages/Ingest";
import { Landing } from "@/pages/Landing";
// Lazy: only these two pages draw with Cytoscape, and only Rules needs
// react-jsonschema-form (ADR-0042).
const Rules = lazy(() => import("@/pages/Rules").then((m) => ({ default: m.Rules })));
const Graph = lazy(() => import("@/pages/Graph").then((m) => ({ default: m.Graph })));
import { Instances } from "@/pages/Instances";
import { InstanceDetail } from "@/pages/InstanceDetail";
import { Plugins } from "@/pages/Plugins";

// One shared QueryClientProvider at the app root (ADR-0015) — every page's
// server state, including job-status polling, goes through this client.
// One retry instead of TanStack's default three: with three, a failed load
// showed "Loading…" for about 7 s before its error (#75).
const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1 } } });

// A data router, so a page can block in-app navigation while it has unsaved
// edits (useBlocker; the Rules page does, ADR-0042).
const router = createBrowserRouter([
  // The shell's layout route comes first: as the root route, it's the one
  // that shows an unknown URL's error.
  {
    element: <Layout />,
    // An unknown URL or a page that throws keeps the nav, instead of
    // React Router's bare default error screen.
    errorElement: <Layout error />,
    children: [
      { path: "/ingest", element: <Ingest /> },
      {
        path: "/rules/:configId?",
        element: (
          <Suspense fallback={null}>
            <Rules />
          </Suspense>
        ),
      },
      {
        path: "/graph",
        element: (
          <Suspense fallback={null}>
            <Graph />
          </Suspense>
        ),
      },
      { path: "/instances", element: <Instances /> },
      { path: "/instances/:id", element: <InstanceDetail /> },
      { path: "/plugins", element: <Plugins /> },
    ],
  },
  // Outside the shell: no top nav (ADR-0023).
  { path: "/", element: <Landing />, errorElement: <Layout error /> },
]);

function Layout({ error = false }: { error?: boolean }) {
  return (
    <>
      {/* Desktop-only persistent top nav (ADR-0013), tabs per ADR-0026 and ADR-0033 */}
      <TopNav />
      <main className="mx-auto max-w-[1180px] px-6 pt-5">{error ? <RouteError /> : <Outlet />}</main>
    </>
  );
}

function RouteError() {
  const error = useRouteError();
  const notFound = isRouteErrorResponse(error) && error.status === 404;
  return (
    <div className="pt-4">
      <h1 className="text-lg font-semibold text-[var(--ink)]">{notFound ? "Page not found" : "Something went wrong"}</h1>
      <p className="mt-1.5 text-sm text-[var(--ink-muted)]">
        {notFound
          ? "There's no page at this address."
          : error instanceof Error
            ? error.message
            : "This page hit an unexpected error."}
      </p>
      {/* A way back from a dead end (#75). */}
      <Link to="/" className="mt-3 inline-block text-sm text-[var(--accent)] underline">
        Go to the start page
      </Link>
    </div>
  );
}

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ConfirmDialogProvider>
        <RouterProvider router={router} />
        <Toaster />
      </ConfirmDialogProvider>
    </QueryClientProvider>
  );
}

export default App;
