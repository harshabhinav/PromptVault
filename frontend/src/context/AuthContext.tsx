import React, { createContext, useContext, useEffect, useState } from "react";
import type { Session, User } from "@supabase/supabase-js";
import { supabase } from "../lib/supabase";

export interface UserProfile {
  id: string;
  email: string;
  name?: string;
  user_metadata?: {
    full_name?: string;
  };
}

export interface SessionInfo {
  access_token: string;
}

interface AuthContextType {
  user: UserProfile | null;
  session: SessionInfo | null;
  token: string | null;
  loading: boolean;
  isAuthenticated: boolean;
  signInWithEmail: (email: string, password: string) => Promise<{ error: Error | null }>;
  signUp: (fullName: string, email: string, password: string) => Promise<{ error: Error | null; requires_verification?: boolean; message?: string }>;
  resendVerification: (email: string) => Promise<{ error: Error | null; message?: string }>;
  signInWithGoogle: () => Promise<{ error: Error | null }>;
  signOut: () => Promise<{ error: Error | null }>;
}

const TOKEN_KEY = "promptvault_token";
const USER_KEY = "promptvault_user";

const AuthContext = createContext<AuthContextType | undefined>(undefined);

const toProfile = (u: User | null): UserProfile | null => {
  if (!u) return null;
  const fullName =
    (u.user_metadata?.full_name as string | undefined) ||
    (u.user_metadata?.name as string | undefined);
  const email = u.email || "";
  return {
    id: u.id,
    email,
    name: fullName,
    user_metadata: { full_name: fullName || (email ? email.split("@")[0] : "") },
  };
};

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  const applySession = (s: Session | null) => {
    if (s) {
      const profile = toProfile(s.user);
      setToken(s.access_token);
      setSession({ access_token: s.access_token });
      setUser(profile);
      localStorage.setItem(TOKEN_KEY, s.access_token);
      if (profile) localStorage.setItem(USER_KEY, JSON.stringify(profile));
    } else {
      setToken(null);
      setSession(null);
      setUser(null);
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(USER_KEY);
    }
  };

  useEffect(() => {
    let active = true;
    supabase.auth.getSession().then(({ data }) => {
      if (!active) return;
      applySession(data.session);
      setLoading(false);
    });
    const { data: sub } = supabase.auth.onAuthStateChange((_event, s) => {
      if (!active) return;
      applySession(s);
      setLoading(false);
    });
    return () => {
      active = false;
      sub.subscription.unsubscribe();
    };
  }, []);

  const signInWithEmail = async (email: string, password: string) => {
    if (!email || !password) {
      return { error: new Error("Email and password are required.") };
    }
    const { error } = await supabase.auth.signInWithPassword({ email, password });
    if (error) return { error: new Error(error.message) };
    return { error: null };
  };

  const signUp = async (fullName: string, email: string, password: string) => {
    if (!fullName || !email || !password) {
      return { error: new Error("All fields are required.") };
    }
    const { data, error } = await supabase.auth.signUp({
      email,
      password,
      options: { data: { full_name: fullName } },
    });
    if (error) return { error: new Error(error.message) };

    if (!data.session) {
      const { error: signInError } = await supabase.auth.signInWithPassword({ email, password });
      if (signInError) return { error: new Error(signInError.message) };
    }
    return { error: null, requires_verification: false };
  };

  const resendVerification = async (_email: string) => {
    return { error: null, message: "Email verification is disabled." };
  };

  const signInWithGoogle = async () => {
    return { error: new Error("Google sign-in is not enabled in testing mode. Use email and password.") };
  };

  const signOut = async () => {
    const { error } = await supabase.auth.signOut();
    applySession(null);
    if (error) return { error: new Error(error.message) };
    return { error: null };
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        session,
        token,
        loading,
        isAuthenticated: Boolean(user && token),
        signInWithEmail,
        signUp,
        resendVerification,
        signInWithGoogle,
        signOut,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = (): AuthContextType => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
};
