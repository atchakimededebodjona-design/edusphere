"use client";

import { NewAnnouncementBanner } from "@/components/notifications/NewAnnouncementBanner";
import { ShellFrame, useShellLogout } from "@/components/shell/ShellFrame";
import { ShellTopBar } from "@/components/shell/ShellTopBar";
import { useAuth } from "@/lib/auth/useAuth";
import { STUDENT_MENU, bottomItems } from "@/lib/navigation/menus";
import { useUnreadNotifications } from "@/lib/notifications/useUnreadNotifications";
import { useMyPhoto } from "@/lib/photos/useMyPhoto";

// 2026-12-01 — espace élève (migration 0039) : même cadre que l'espace parent
// (components/parent-shell/ParentShell.tsx). Accueil, notes, frais et notifications.
export function StudentShell({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const onLogout = useShellLogout();
  const unread = useUnreadNotifications(Boolean(user));
  const myPhoto = useMyPhoto();
  const logout = () => void onLogout();

  return (
    <ShellFrame
      menu={STUDENT_MENU}
      bottom={bottomItems(STUDENT_MENU, "student")}
      sideTitle="Espace élève"
      logoutLabel="Déconnexion"
      onLogout={logout}
      banner={<NewAnnouncementBanner inboxHref="/student/notifications" />}
      topBar={
        <ShellTopBar
          brandHref="/student"
          notificationsHref="/student/notifications"
          unreadCount={unread.count}
          userName={user?.full_name ?? ""}
          roleText="Élève"
          photoPath={myPhoto.path}
          photoVersion={myPhoto.version}
          logoutLabel="Déconnexion"
          onLogout={logout}
        />
      }
    >
      {children}
    </ShellFrame>
  );
}
