// De EFF-woordenlijst (7776 woorden, zowat 25 KiB gzip) laadt pas als ze nodig is: voor een wachtzin uit
// de generator of een vingerafdrukzin (backlog 267). Zo zit ze niet in de download van Mijn kluis.

export const EFF_WORD_COUNT = 7776;

let words: Promise<readonly string[]> | null = null;

export function loadEffWords(): Promise<readonly string[]> {
  words ??= import("./effWords").then(
    (m) => m.EFF_WORDS,
    (err: unknown) => {
      words = null; // netwerkfout: de volgende keer opnieuw proberen
      throw err;
    },
  );
  return words;
}
