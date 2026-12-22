import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import type { User } from "../api/client";
import { useAuth } from "./useAuth";

const STORAGE_KEY = "contentHub.rolePreview";

type RolePreviewContextValue = {
  // Only true for the real signed-in user's own role, never for a previewed one —
  // this is what gates the switcher control itself so an it_master previewing a
  // lower role can always find their way back.
  isAvailable: boolean;
  previewRole: User["role"] | null;
  setPreviewRole: (role: User["role"] | null) => void;
};

const RolePreviewContext = createContext<RolePreviewContextValue | undefined>(undefined);

function readStoredRole(): User["role"] | null {
  if (typeof window === "undefined") return null;
  return (window.sessionStorage.getItem(STORAGE_KEY) as User["role"] | null) ?? null;
}

export function RolePreviewProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const isAvailable = user?.role === "it_master";
  const [previewRole, setPreviewRoleState] = useState<User["role"] | null>(readStoredRole);

  useEffect(() => {
    if (!isAvailable && previewRole) {
      setPreviewRoleState(null);
      window.sessionStorage.removeItem(STORAGE_KEY);
    }
  }, [isAvailable, previewRole]);

  const setPreviewRole = useCallback((role: User["role"] | null) => {
    setPreviewRoleState(role);
    if (role) {
      window.sessionStorage.setItem(STORAGE_KEY, role);
    } else {
      window.sessionStorage.removeItem(STORAGE_KEY);
    }
  }, []);

  const value = useMemo(
    () => ({
      isAvailable,
      previewRole: isAvailable ? previewRole : null,
      setPreviewRole,
    }),
    [isAvailable, previewRole, setPreviewRole],
  );

  return <RolePreviewContext.Provider value={value}>{children}</RolePreviewContext.Provider>;
}

export function useRolePreview(): RolePreviewContextValue {
  const context = useContext(RolePreviewContext);
  if (!context) {
    throw new Error("useRolePreview must be used within RolePreviewProvider");
  }
  return context;
}
