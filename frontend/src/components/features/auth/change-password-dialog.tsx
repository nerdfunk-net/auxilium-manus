"use client";

import { ChangePasswordForm } from "@/components/features/auth/change-password-form";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

/**
 * Forced password change (the account's must_change_password flag). Not dismissable: it closes
 * only because a successful change clears the flag. The voluntary change is on the profile page.
 */
export function ForcedChangePasswordDialog() {
  return (
    <Dialog open>
      <DialogContent
        className="sm:max-w-md"
        hideCloseButton
        onEscapeKeyDown={(event) => event.preventDefault()}
        onPointerDownOutside={(event) => event.preventDefault()}
      >
        <DialogHeader>
          <DialogTitle>Change password</DialogTitle>
          <DialogDescription>You must set a new password before continuing.</DialogDescription>
        </DialogHeader>
        <ChangePasswordForm />
      </DialogContent>
    </Dialog>
  );
}
