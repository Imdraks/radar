"use client";

import { RadarLoader } from '@/components/ui/radar-loader';
import { useEffect, useState } from "react";
import { useRouter, usePathname } from "next/navigation";
import { useAuthStore } from "@/store/auth";
import { loginDestination, privacyIntentQuery, privacySettingsPath, requestsPrivacy } from '@/lib/login-destination';

interface ProtectedRouteProps {
  children: React.ReactNode;
  requiredRoles?: string[];
}

export function ProtectedRoute({ children, requiredRoles }: ProtectedRouteProps) {
  const router = useRouter();
  const pathname = usePathname();
  const { user, isAuthenticated, isLoading, fetchUser } = useAuthStore();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!mounted) return;
    fetchUser();
  }, [mounted, fetchUser]);

  useEffect(() => {
    if (!mounted) return;
    
    // Redirect to login if not authenticated
    if (!isLoading && !isAuthenticated) {
      const privacyRequested = pathname === privacySettingsPath ||
        (pathname === '/account/setup' && requestsPrivacy(new URLSearchParams(window.location.search)));
      router.push('/login' + (privacyRequested ? privacyIntentQuery : ''));
    }
  }, [mounted, isLoading, isAuthenticated, pathname, router]);

  // Redirect based on role
  useEffect(() => {
    if (!mounted || isLoading || !isAuthenticated || !user) return;
    
    const isAdmin = user.is_superuser === true;

    if ((user.must_change_password || user.security_setup_pending) && pathname !== '/account/setup') {
      router.replace(loginDestination(user, pathname === privacySettingsPath));
      return;
    }

    // Non-admin trying to access admin-only pages → redirect to today
    const adminOnlyPages = ['/admin', '/workspaces', '/users', '/sources', '/source-health'];
    const isAdminOnlyPage = adminOnlyPages.some(p => pathname === p || pathname.startsWith(p + '/'));
    if (!isAdmin && isAdminOnlyPage) {
      router.push("/today");
      return;
    }
    
  }, [mounted, isLoading, isAuthenticated, user, pathname, router]);

  // Check roles
  useEffect(() => {
    if (!mounted) return;
    
    if (!isLoading && isAuthenticated && user && requiredRoles?.length) {
      if (!user.is_superuser && !requiredRoles.includes(user.role)) {
        router.push("/unauthorized");
      }
    }
  }, [mounted, isLoading, isAuthenticated, user, requiredRoles, router]);

  // Show loading until mounted and auth checked
  if (!mounted || isLoading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <RadarLoader label="Connexion à votre espace…" />
      </div>
    );
  }

  // Require authentication
  if (!isAuthenticated) {
    return null;
  }

  if (user && (user.must_change_password || user.security_setup_pending) && pathname !== '/account/setup') return null;

  const platformPage = ['/admin', '/workspaces', '/users', '/sources', '/source-health'].some(p => pathname === p || pathname.startsWith(p + '/'));
  if ((platformPage && user?.is_superuser !== true) ||
      (requiredRoles?.length && user && !user.is_superuser && !requiredRoles.includes(user.role))) {
    return null;
  }

  return <>{children}</>;
}

export default ProtectedRoute;
