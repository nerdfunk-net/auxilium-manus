"use client";

import { ChangePasswordForm } from "@/components/features/auth/change-password-form";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuthStore } from "@/lib/auth-store";

export function ProfilePage() {
  const username = useAuthStore((state) => state.user?.username);

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mx-auto max-w-md space-y-6">
        <div>
          <h1 className="text-3xl font-bold text-foreground">Profile</h1>
          {username ? (
            <p className="text-sm text-muted-foreground">
              Signed in as <span className="font-medium text-foreground">{username}</span>
            </p>
          ) : null}
        </div>
        <Card>
          <CardHeader>
            <CardTitle>Change password</CardTitle>
            <p className="text-sm text-muted-foreground">
              Choose a new password for your account.
            </p>
          </CardHeader>
          <CardContent>
            <ChangePasswordForm />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
