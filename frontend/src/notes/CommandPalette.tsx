import { useCallback, useEffect, useState } from "react";
import { QuickPicker, type PickerOption } from "../components/QuickPicker";
import { loadRecentCommands, pushRecentCommand, rankCommands, type Command } from "./commands";
import { t as tx } from "../i18n";

/** Commandopalet (Ctrl+P): alle acties van Notities, op naam te zoeken, zoals in Obsidian. */
export function CommandPalette({ open, commands, onClose }: { open: boolean; commands: Command[]; onClose: () => void }) {
  const [recent, setRecent] = useState<string[]>([]);
  useEffect(() => {
    if (open) setRecent(loadRecentCommands());
  }, [open]);
  const options = useCallback(
    (q: string): PickerOption[] =>
      rankCommands(commands, q, recent).map(({ command: c, recent: r }) => ({
        key: c.id,
        label: (
          <span className="command-option">
            <span>{c.name}</span>
            {c.hotkey && <kbd className="muted small">{c.hotkey}</kbd>}
          </span>
        ),
        hint: r ? tx("notesUi.commands.recentlyUsed") : undefined,
      })),
    [commands, recent],
  );
  return (
    <QuickPicker
      title={tx("notesUi.commands.title")}
      open={open}
      inputLabel={tx("notesUi.commands.inputLabel")}
      listLabel={tx("notesUi.commands.listLabel")}
      placeholder={tx("notesUi.commands.placeholder")}
      options={options}
      empty={() => tx("notesUi.commands.noCommands")}
      footer={tx("notesUi.commands.footer")}
      onPick={(o) => {
        const c = commands.find((x) => x.id === o.key);
        onClose();
        if (!c) return;
        pushRecentCommand(c.id);
        // Na het sluiten: een commando dat zelf een venster opent of de focus zet, krijgt ze.
        setTimeout(c.run, 0);
      }}
      onClose={onClose}
    />
  );
}
