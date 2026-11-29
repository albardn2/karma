import { ArrowDown, ArrowUp, Columns3 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { ScrollArea } from "@/components/ui/scroll-area";
import { useLanguage } from "@/contexts/LanguageContext";
import type { ColumnMeta } from "./types";

interface ColumnChooserProps {
  columns: ColumnMeta[];
  // visible column names, in display order
  visible: string[];
  onChange: (visible: string[]) => void;
}

/**
 * Pick which fields to show and in what order. Reordering is up/down buttons
 * rather than drag-and-drop, to avoid adding a dependency.
 */
export function ColumnChooser({ columns, visible, onChange }: ColumnChooserProps) {
  const { t } = useLanguage();
  // visible columns first in their display order, then the hidden ones in table order
  const hidden = columns.map((c) => c.name).filter((n) => !visible.includes(n));
  const ordered = [...visible, ...hidden];

  const toggle = (name: string, on: boolean) => {
    if (on) onChange([...visible, name]);
    // at least one column must stay visible
    else if (visible.length > 1) onChange(visible.filter((n) => n !== name));
  };

  const move = (name: string, delta: number) => {
    const i = visible.indexOf(name);
    const j = i + delta;
    if (i < 0 || j < 0 || j >= visible.length) return;
    const next = [...visible];
    [next[i], next[j]] = [next[j], next[i]];
    onChange(next);
  };

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" className="gap-1">
          <Columns3 className="h-4 w-4" />
          {t("dataBrowser.columns")} ({visible.length}/{columns.length})
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-72 p-2" align="start">
        <div className="mb-2 flex justify-end">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => onChange(columns.map((c) => c.name))}
          >
            {t("dataBrowser.showAll")}
          </Button>
        </div>
        <ScrollArea className="h-72">
          <ul className="space-y-1 pe-2">
            {ordered.map((name) => {
              const isVisible = visible.includes(name);
              const index = visible.indexOf(name);
              return (
                <li key={name} className="flex items-center gap-2 rounded px-1 py-0.5 hover:bg-muted">
                  <Checkbox
                    id={`col-${name}`}
                    checked={isVisible}
                    onCheckedChange={(c) => toggle(name, c === true)}
                  />
                  <label htmlFor={`col-${name}`} className="flex-1 truncate font-mono text-xs" dir="ltr">
                    {name}
                  </label>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-6 w-6"
                    disabled={!isVisible || index === 0}
                    aria-label={t("dataBrowser.moveUp")}
                    onClick={() => move(name, -1)}
                  >
                    <ArrowUp className="h-3 w-3" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-6 w-6"
                    disabled={!isVisible || index === visible.length - 1}
                    aria-label={t("dataBrowser.moveDown")}
                    onClick={() => move(name, 1)}
                  >
                    <ArrowDown className="h-3 w-3" />
                  </Button>
                </li>
              );
            })}
          </ul>
        </ScrollArea>
      </PopoverContent>
    </Popover>
  );
}
