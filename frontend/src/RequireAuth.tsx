import { useEffect } from "react";
import { Navigate, Outlet, useLocation } from "react-router";
import { ApiError, tokenStore } from "./api/client";
import { useMe } from "./api/hooks";
import { ErrorScreen, LoadingScreen } from "./components/ui";

export function RequireAuth() {
  const location = useLocation();
  const hasToken = !!tokenStore.get();
  const me = useMe();
  const expired = me.error instanceof ApiError && me.error.status === 401;

  useEffect(() => {
    if (expired) tokenStore.set(null);
  }, [expired]);

  if (!hasToken || expired) return <Navigate to="/sign-in" replace state={{ from: location.pathname }} />;
  if (me.isPending) return <LoadingScreen />;
  if (me.isError) return <ErrorScreen message={me.error.message} />;
  return <Outlet />;
}
