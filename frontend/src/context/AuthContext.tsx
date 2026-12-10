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

  // Supabase returns raw backend strings ("Invalid login credentials",
  // "Email not confirmed", "User already registered"…). Translate the common
  // ones into something that tells the user what to actually do.
  const friendlyAuthError = (raw: string): string => {
    const m = (raw || "").toLowerCase();
    if (m.includes("invalid login credentials")) {
      return "Wrong email or password. Check them and try again.";
    }
    if (m.includes("email not confirmed")) {
      return "Your email isn't verified yet — check your inbox for the confirmation link.";
    }
    if (m.includes("user already registered") || m.includes("already been registered")) {
      return "An account with that email already exists. Try signing in instead.";
    }
    if (m.includes("password should be at least")) {
      return "Password must be at least 6 characters long.";
    }
    if (m.includes("email rate limit")) {
      return "The sign-up email service has hit its hourly limit. Try again in about an hour, or contact the admin.";
    }
    if (m.includes("rate limit") || m.includes("too many requests")) {
      return "Too many attempts. Wait a minute and try again.";
    }
    if (m.includes("invalid email")) {
      return "That doesn't look like a valid email address.";
    }
    if (m.includes("signup is disabled") || m.includes("signups not allowed")) {
      return "New sign-ups are temporarily disabled on this workspace.";
    }
    if (m.includes("failed to fetch") || m.includes("networkerror")) {
      return "Can't reach the auth server. Check your internet and try again.";
    }
    return raw || "Authentication failed. Try again.";
  };

  const signInWithEmail = async (email: string, password: string) => {
    const e = email.trim().toLowerCase();
    if (!e || !password) {
      return { error: new Error("Email and password are required.") };
    }
    const { error } = await supabase.auth.signInWithPassword({ email: e, password });
    if (error) return { error: new Error(friendlyAuthError(error.message)) };
    return { error: null };
  };

  const signUp = async (fullName: string, email: string, password: string) => {
    const name = fullName.trim();
    const e = email.trim().toLowerCase();
    if (!name || !e || !password) {
      return { error: new Error("All fields are required.") };
    }
    if (password.length < 6) {
      return { error: new Error("Password must be at least 6 characters long.") };
    }

    // Tell Supabase where to send the user back after they click the
    // confirmation link, in case email confirmation is enabled on the project.
    const redirectTo = `${window.location.origin}/login`;

    const { data, error } = await supabase.auth.signUp({
      email: e,
      password,
      options: {
        data: { full_name: name },
        emailRedirectTo: redirectTo,
      },
    });
    if (error) return { error: new Error(friendlyAuthError(error.message)) };

    // Project has email confirmation OFF: Supabase returns a session right away
    // and onAuthStateChange has already logged us in. Done.
    if (data.session) {
      return { error: null, requires_verification: false };
    }

    // Project has email confirmation ON: no session, user must click the link
    // in the email before we can sign them in. Do NOT try to signInWithPassword
    // here — it will just fail with "Email not confirmed" and look like signup
    // itself failed.
    return {
      error: null,
      requires_verification: true,
      message: "Check your email for a confirmation link to activate your account.",
    };
  };

  const resendVerification = async (email: string) => {
    const e = email.trim().toLowerCase();
    if (!e) {
      return { error: new Error("Enter your email first.") };
    }
    const { error } = await supabase.auth.resend({
      type: "signup",
      email: e,
      options: { emailRedirectTo: `${window.location.origin}/login` },
    });
    if (error) return { error: new Error(friendlyAuthError(error.message)) };
    return { error: null, message: "A fresh confirmation link is on its way." };
  };

  const signInWithGoogle = async () => {
    const { error } = await supabase.auth.signInWithOAuth({
      provider: "google",
      options: { redirectTo: `${window.location.origin}/` },
    });
    if (error) {
      const m = error.message.toLowerCase();
      if (m.includes("provider is not enabled")) {
        return {
          error: new Error(
            "Google sign-in isn't enabled on the Supabase project. Use email and password for now."
          ),
        };
      }
      return { error: new Error(friendlyAuthError(error.message)) };
    }
    return { error: null };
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
