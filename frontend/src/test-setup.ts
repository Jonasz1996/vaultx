// Vóór elke testfile: de talen laden (in de browser wacht main.tsx hierop vóór de eerste render).
import { loadAll } from "./i18n";

await loadAll();
