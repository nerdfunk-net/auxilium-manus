import { useMutation } from "@tanstack/react-query";

import { useApi } from "@/hooks/use-api";
import { useToast } from "@/hooks/use-toast";
import { saveTextFile } from "@/lib/file-utils";

export function useInventoryExportMutation() {
  const { apiCall } = useApi();
  const { toast } = useToast();

  return useMutation({
    mutationFn: async (inventoryId: number) => {
      const response = await apiCall<{
        version: number;
        metadata: {
          name: string;
          description: string;
          scope: string;
          exportedAt: string;
          exportedBy: string;
          originalId: number;
        };
        conditionTree: unknown;
      }>(`sources/nautobot/export/${inventoryId}`, { method: "GET" });

      saveTextFile(
        `inventory-${response.metadata.name.replace(/[^a-z0-9]/gi, "-").toLowerCase()}-${Date.now()}.json`,
        JSON.stringify(response, null, 2),
        "application/json",
      );
    },
    onSuccess: () => {
      toast({
        title: "Export complete",
        description: "Inventory JSON was downloaded.",
      });
    },
    onError: (error: Error) => {
      toast({
        title: "Export failed",
        description: error.message,
        variant: "destructive",
      });
    },
  });
}
