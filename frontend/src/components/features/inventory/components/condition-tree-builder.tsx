"use client";

import {
  ChevronLeft,
  Filter,
  FolderOpen,
  HelpCircle,
  ListChecks,
  Play,
  Save,
  Settings,
} from "lucide-react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";

import type {
  ConditionGroup as ConditionGroupType,
  ConditionItem as ConditionItemType,
  ConditionTree,
  CustomField,
  FieldOption,
} from "../types/device-selector";
import { findAllDevicesConflict } from "../utils/all-devices-conflicts";

import { AddConditionBar } from "./add-condition-bar";
import { ConditionGroup } from "./condition-group";
import { ConditionItem } from "./condition-item";

interface ConditionTreeBuilderProps {
  conditionTree: ConditionTree;
  setConditionTree: (
    tree: ConditionTree | ((prev: ConditionTree) => ConditionTree),
  ) => void;
  currentGroupPath: string[];
  setCurrentGroupPath: (path: string[]) => void;
  addConditionToTree: (
    field: string,
    operator: string,
    value: string,
    negate?: boolean,
  ) => void;
  addGroup: (logic: "AND" | "OR", negate: boolean) => void;
  removeItemFromTree: (id: string) => void;
  updateGroupLogic: (id: string, logic: "AND" | "OR") => void;
  findGroupPath: (id: string) => string[] | null;
  currentField: string;
  setCurrentField: (value: string) => void;
  currentOperator: string;
  setCurrentOperator: (value: string) => void;
  currentValue: string;
  setCurrentValue: (value: string) => void;
  currentLogic: string;
  setCurrentLogic: (value: string) => void;
  currentNegate: boolean;
  setCurrentNegate: (value: boolean) => void;
  fieldOptions: FieldOption[];
  operatorOptions: FieldOption[];
  fieldValues: FieldOption[];
  customFields: CustomField[];
  handleFieldChange: (field: string) => void;
  handleOperatorChange: (operator: string) => void;
  handleCustomFieldSelect: (value: string) => void;
  selectedCustomField: string;
  isLoadingFieldValues: boolean;
  isLoadingCustomFields: boolean;
  sourceReady: boolean;
  onPreview: () => void;
  isLoadingPreview: boolean;
  showActions?: boolean;
  showSaveLoad?: boolean;
  loadedInventoryName?: string;
  onSaveCurrent?: () => void;
  isSavingCurrent?: boolean;
  onOpenSaveAsModal: () => void;
  onOpenLoadModal: () => void;
  onOpenManageModal: () => void;
  onShowHelp: () => void;
  onShowLogicalTree: () => void;
  selectionMode: boolean;
  onToggleSelectionMode: () => void;
}

export function ConditionTreeBuilder({
  conditionTree,
  setConditionTree,
  currentGroupPath,
  setCurrentGroupPath,
  addConditionToTree,
  addGroup,
  removeItemFromTree,
  updateGroupLogic,
  findGroupPath,
  currentField,
  currentOperator,
  currentValue,
  setCurrentValue,
  currentLogic,
  setCurrentLogic,
  currentNegate,
  setCurrentNegate,
  fieldOptions,
  operatorOptions,
  fieldValues,
  customFields,
  handleFieldChange,
  handleOperatorChange,
  handleCustomFieldSelect,
  selectedCustomField,
  isLoadingFieldValues,
  isLoadingCustomFields,
  sourceReady,
  onPreview,
  isLoadingPreview,
  showActions = true,
  showSaveLoad = true,
  loadedInventoryName,
  onSaveCurrent,
  isSavingCurrent,
  onOpenSaveAsModal,
  onOpenLoadModal,
  onOpenManageModal,
  onShowHelp,
  onShowLogicalTree,
  selectionMode,
  onToggleSelectionMode,
}: ConditionTreeBuilderProps) {
  // All Devices under OR beside other conditions is every device; the backend refuses it too.
  const allDevicesConflict = findAllDevicesConflict(conditionTree);

  const getFieldLabel = (field: string) => {
    const option = fieldOptions.find((opt) => opt.value === field);
    return option?.label ?? field;
  };

  const setTargetGroup = (groupId: string | null) => {
    if (groupId === null) {
      setCurrentGroupPath([]);
    } else {
      const path = findGroupPath(groupId);
      if (path) {
        setCurrentGroupPath(path);
      }
    }
  };

  const getCurrentTargetName = () => {
    if (currentGroupPath.length === 0) {
      return "Root";
    }

    const findGroupById = (
      items: (ConditionItemType | ConditionGroupType)[],
      groupId: string,
    ): ConditionGroupType | null => {
      for (const item of items) {
        if ("type" in item && item.type === "group") {
          if (item.id === groupId) {
            return item;
          }
          const found = findGroupById(item.items, groupId);
          if (found) return found;
        }
      }
      return null;
    };

    const targetGroupId = currentGroupPath[currentGroupPath.length - 1];
    if (!targetGroupId) {
      return `Group ${currentGroupPath.length}`;
    }

    const group = findGroupById(conditionTree.items, targetGroupId);
    if (group) {
      return `Group (${group.internalLogic})`;
    }

    return `Group ${currentGroupPath.length}`;
  };

  const isItemAtRootLevel = (itemId: string): boolean =>
    conditionTree.items.some((item) => item.id === itemId);

  return (
    <div className="rounded-lg border-0 bg-card p-0 shadow-lg">
      <div className="flex items-center justify-between rounded-t-lg bg-gradient-to-r from-info-foreground/80 to-info-foreground px-4 py-2 text-info">
        <div className="flex items-center space-x-2">
          <Filter className="h-4 w-4" />
          <span className="text-sm font-medium">Device Filter</span>
          {loadedInventoryName ? (
            <span className="ml-1 rounded bg-info/20 px-2 py-0.5 text-xs text-info/80">
              Inventory loaded: {loadedInventoryName}
            </span>
          ) : null}
        </div>
        <button
          className="flex items-center gap-1.5 rounded px-2.5 py-1 text-xs text-info/90 transition-colors hover:bg-info/20 hover:text-info"
          onClick={onShowHelp}
          title="Show help and examples"
          type="button"
        >
          <HelpCircle className="h-3.5 w-3.5" />
          <span>Help</span>
        </button>
      </div>
      <div className="bg-gradient-to-b from-card to-muted p-6">
        <AddConditionBar
          addConditionToTree={addConditionToTree}
          addGroup={addGroup}
          conditionTree={conditionTree}
          currentField={currentField}
          currentGroupPath={currentGroupPath}
          currentLogic={currentLogic}
          currentNegate={currentNegate}
          currentOperator={currentOperator}
          currentValue={currentValue}
          customFields={customFields}
          fieldOptions={fieldOptions}
          fieldValues={fieldValues}
          getCurrentTargetName={getCurrentTargetName}
          handleCustomFieldSelect={handleCustomFieldSelect}
          handleFieldChange={handleFieldChange}
          handleOperatorChange={handleOperatorChange}
          isLoadingCustomFields={isLoadingCustomFields}
          isLoadingFieldValues={isLoadingFieldValues}
          onShowLogicalTree={onShowLogicalTree}
          operatorOptions={operatorOptions}
          selectedCustomField={selectedCustomField}
          setConditionTree={setConditionTree}
          setCurrentLogic={setCurrentLogic}
          setCurrentNegate={setCurrentNegate}
          setCurrentValue={setCurrentValue}
          sourceReady={sourceReady}
        />

        <div className="mt-6">
          <Label className="text-base font-medium">Logical Expression</Label>
          <div className="mt-2 min-h-[60px] rounded-lg bg-muted p-4">
            {conditionTree.items.length === 0 ? (
              <p className="text-sm italic text-muted-foreground">
                No conditions added yet. Add conditions or groups above to filter devices.
              </p>
            ) : (
              <div className="space-y-2">
                <div className="mb-2 flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
                  Root logic:{" "}
                  <Badge variant="outline">{conditionTree.internalLogic}</Badge>
                  <Button
                    className="h-5 text-xs"
                    onClick={() => {
                      setConditionTree((prev) => ({
                        ...prev,
                        internalLogic: prev.internalLogic === "AND" ? "OR" : "AND",
                      }));
                    }}
                    size="sm"
                    type="button"
                    variant="ghost"
                  >
                    Toggle
                  </Button>
                  {currentGroupPath.length > 0 ? (
                    <Button
                      className="h-5 text-xs"
                      onClick={() => setTargetGroup(null)}
                      size="sm"
                      title="Return to root level"
                      type="button"
                      variant="outline"
                    >
                      <ChevronLeft className="mr-1 h-3 w-3" />
                      Back to Root
                    </Button>
                  ) : null}
                </div>
                {conditionTree.items.map((item, index) => (
                  <div key={item.id}>
                    {"type" in item && item.type === "group" ? (
                      <ConditionGroup
                        currentGroupPath={currentGroupPath}
                        getFieldLabel={getFieldLabel}
                        group={item as ConditionGroupType}
                        isAtRoot
                        isFirst={index === 0}
                        isItemAtRootLevel={isItemAtRootLevel}
                        onRemove={removeItemFromTree}
                        onSetTargetGroup={setTargetGroup}
                        onUpdateLogic={updateGroupLogic}
                      />
                    ) : (
                      <ConditionItem
                        getFieldLabel={getFieldLabel}
                        item={item as ConditionItemType}
                        onRemove={removeItemFromTree}
                      />
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
          {allDevicesConflict ? (
            <Alert className="mt-2" variant="destructive">
              <AlertDescription>{allDevicesConflict}</AlertDescription>
            </Alert>
          ) : null}
        </div>

        {showActions ? (
          <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                className="flex items-center space-x-2 border-0 bg-success-foreground text-success hover:bg-success-foreground/90 disabled:bg-muted-foreground"
                disabled={
                  conditionTree.items.length === 0 ||
                  isLoadingPreview ||
                  !sourceReady ||
                  allDevicesConflict !== null
                }
                onClick={onPreview}
                type="button"
              >
                <Play className="h-4 w-4" />
                <span>{isLoadingPreview ? "Loading..." : "Preview Results"}</span>
              </Button>
              {showSaveLoad ? (
                <>
                  <Button
                    className="flex items-center space-x-2 border-0 bg-info-foreground text-info hover:bg-info-foreground/90 disabled:bg-muted-foreground"
                    disabled={
                      !loadedInventoryName ||
                      conditionTree.items.length === 0 ||
                      isSavingCurrent ||
                      allDevicesConflict !== null
                    }
                    onClick={onSaveCurrent}
                    title={
                      !loadedInventoryName
                        ? "Load an inventory first to use Save"
                        : "Overwrite the loaded inventory"
                    }
                    type="button"
                  >
                    <Save className="h-4 w-4" />
                    <span>{isSavingCurrent ? "Saving..." : "Save"}</span>
                  </Button>
                  <Button
                    className="flex items-center space-x-2 border-0 bg-info-foreground text-info hover:bg-info-foreground/90 disabled:bg-muted-foreground"
                    disabled={conditionTree.items.length === 0 || allDevicesConflict !== null}
                    onClick={onOpenSaveAsModal}
                    title="Save as a new inventory"
                    type="button"
                  >
                    <Save className="h-4 w-4" />
                    <span>Save as</span>
                  </Button>
                  <Button
                    className="flex items-center space-x-2"
                    onClick={onOpenLoadModal}
                    type="button"
                    variant="outline"
                  >
                    <FolderOpen className="h-4 w-4" />
                    <span>Load</span>
                  </Button>
                  <Button
                    className="flex items-center space-x-2 border-purple-300 text-purple-600 hover:bg-purple-50 hover:text-purple-700"
                    onClick={onOpenManageModal}
                    type="button"
                    variant="outline"
                  >
                    <Settings className="h-4 w-4" />
                    <span>Manage Inventory</span>
                  </Button>
                </>
              ) : null}
            </div>
            <Button
              className="flex items-center space-x-2"
              onClick={onToggleSelectionMode}
              title="Build an inventory by checking off individual devices instead of a logical expression"
              type="button"
              variant={selectionMode ? "default" : "outline"}
            >
              <ListChecks className="h-4 w-4" />
              <span>Selection Mode</span>
            </Button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
