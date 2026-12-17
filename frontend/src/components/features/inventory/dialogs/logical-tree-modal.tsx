"use client";

import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'

import type { ConditionTree } from "../types/device-selector";
import { CodePreview } from "../components/code-preview";
import { generateConditionTreeAscii } from "../utils/group-utils";

interface LogicalTreeModalProps {
  isOpen: boolean
  onClose: () => void
  conditionTree: ConditionTree
}

export function LogicalTreeModal({
  isOpen,
  onClose,
  conditionTree,
}: LogicalTreeModalProps) {
  const treeVisualization = generateConditionTreeAscii(conditionTree)

  return (
    <Dialog open={isOpen} onOpenChange={open => !open && onClose()}>
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle>Logical Tree Structure</DialogTitle>
          <DialogDescription>
            Visual representation of how conditions are nested and combined.
          </DialogDescription>
        </DialogHeader>
        <CodePreview className="p-4 overflow-x-auto text-sm whitespace-pre">
          {treeVisualization}
        </CodePreview>
        <div className="flex justify-end">
          <Button onClick={onClose}>Close</Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
