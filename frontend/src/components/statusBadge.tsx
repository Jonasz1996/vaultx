// De status van een app uit de catalogus (beschermd, onbeschermd, offline, ...). Een eigen bestand
// (backlog 281): het dashboard zit in de eerste download en heeft enkel dit nodig, niet de formulieren
// uit catalog.tsx.
import { statusInfo } from "../format";
import { Badge } from "./ui";

export function StatusBadge({ status }: { status: string }) {
  const s = statusInfo[status] ?? { label: status, tone: "neutral" as const, hint: "" };
  return (
    <Badge tone={s.tone} title={s.hint}>
      {s.label}
    </Badge>
  );
}
