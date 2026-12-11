import React, { lazy, Suspense } from "react";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionConfig } from "framer-motion";
import { Sparkles } from "lucide-react";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { Layout } from "./components/Layout";
import { PointerTilt } from "./components/motion/PointerTilt";
import { AmbientBackground } from "./components/motion/AmbientBackground";
import { Login } from "./pages/Login";
import { SignUp } from "./pages/SignUp";
import { VerifyEmail } from "./pages/VerifyEmail";

// Heavy workspace routes are lazy-loaded so the auth pages (/login, /signup)
// don't pay their bundle cost, and each workspace page only loads when first
// visited — the sidebar prefetches them on hover (see Sidebar.tsx).
const Dashboard = lazy(() => import("./pages/Dashboard").then((m) => ({ default: m.Dashboard })));
const BlueprintEditor = lazy(() =>
  import("./pages/BlueprintEditor").then((m) => ({ default: m.BlueprintEditor }))
);
const Compare = lazy(() => import("./pages/Compare").then((m) => ({ default: m.Compare })));
const Evaluate = lazy(() => import("./pages/Evaluate").then((m) => ({ default: m.Evaluate })));
const Settings = lazy(() => import("./pages/Settings").then((m) => ({ default: m.Settings })));

// TanStack Query defaults tuned for a "snappy SaaS" feel:
//   * staleTime of 60s means re-entering a cached page is instant — no
//     spinner, no refetch — unless the data is actually stale.
//   * gcTime of 10 min keeps the cache warm across navigations even for
//     pages visited a few minutes ago.
//   * refetchOnWindowFocus/Reconnect stay off so tab switches don't
//     trigger loading flashes.
// Mutations still invalidate the relevant keys explicitly, which refreshes
// data on demand without relying on short stale windows.
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 60_000,
      gcTime: 10 * 60_000,
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
      retry: 1,
    },
  },
});

// Minimal loading placeholder during initial session hydration
const LoadingScreen: React.FC = () => (
  <div className="min-h-screen bg-transparent text-foreground flex flex-col items-center justify-center font-sans select-none relative overflow-hidden">
    <div className="absolute inset-0 bg-dot-pattern opacity-30 pointer-events-none" />
    <div className="h-10 w-10 rounded-xl bg-indigo-600 flex items-center justify-center text-white shadow-lg shadow-indigo-500/25 animate-pulse">
      <Sparkles className="h-5 w-5" />
    </div>
  </div>
);

// Tiny inline fallback for Suspense boundaries around routes. Pages that
// render a cached page immediately still see their full skeleton; this is
// only the brief moment while the lazy chunk downloads on first visit.
const RouteFallback: React.FC = () => (
  <div className="min-h-[40vh] flex items-center justify-center text-muted-foreground text-xs font-sans select-none">
    <div className="h-6 w-6 rounded-full border-2 border-indigo-500/30 border-t-indigo-500 animate-spin" />
  </div>
);

// ProtectedRoute: Redirects unauthenticated users to /login
const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return <LoadingScreen />;
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return <>{children}</>;
};

// PublicOnlyRoute: Redirects authenticated users directly to Dashboard /
const PublicOnlyRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, loading } = useAuth();

  if (loading) {
    return <LoadingScreen />;
  }

  if (isAuthenticated) {
    return <Navigate to="/" replace />;
  }

  return <>{children}</>;
};

export const App: React.FC = () => {
  return (
    <MotionConfig reducedMotion="user">
      <AmbientBackground />
      <PointerTilt />
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <BrowserRouter>
            <Routes>
              {/* Public Auth Routes */}
              <Route
                path="/login"
                element={
                  <PublicOnlyRoute>
                    <Login />
                  </PublicOnlyRoute>
                }
              />
              <Route
                path="/signup"
                element={
                  <PublicOnlyRoute>
                    <Login initialMode="signup" />
                  </PublicOnlyRoute>
                }
              />
              <Route
                path="/verify-email"
                element={
                  <PublicOnlyRoute>
                    <VerifyEmail />
                  </PublicOnlyRoute>
                }
              />

              {/* Protected Workspace Routes */}
              <Route
                path="/"
                element={
                  <ProtectedRoute>
                    <Layout />
                  </ProtectedRoute>
                }
              >
                <Route
                  index
                  element={
                    <Suspense fallback={<RouteFallback />}>
                      <Dashboard />
                    </Suspense>
                  }
                />
                <Route
                  path="editor"
                  element={
                    <Suspense fallback={<RouteFallback />}>
                      <BlueprintEditor />
                    </Suspense>
                  }
                />
                <Route
                  path="git-diff"
                  element={
                    <Suspense fallback={<RouteFallback />}>
                      <Compare />
                    </Suspense>
                  }
                />
                <Route
                  path="ai-evaluation"
                  element={
                    <Suspense fallback={<RouteFallback />}>
                      <Evaluate />
                    </Suspense>
                  }
                />
                <Route
                  path="settings"
                  element={
                    <Suspense fallback={<RouteFallback />}>
                      <Settings />
                    </Suspense>
                  }
                />
                {/* Legacy redirects */}
                <Route path="compare" element={<Navigate to="/git-diff" replace />} />
                <Route path="evaluate" element={<Navigate to="/ai-evaluation" replace />} />
                <Route
                  path="*"
                  element={
                    <div className="text-center py-20 text-muted-foreground font-sans">
                      Page Not Found
                    </div>
                  }
                />
              </Route>
            </Routes>
          </BrowserRouter>
        </AuthProvider>
      </QueryClientProvider>
    </MotionConfig>
  );
};

export default App;
