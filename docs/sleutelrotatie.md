# Sleutel van je kluis vervangen (sleutelrotatie)

Plugin `sleutelrotatie` (standaard aan). Alles in je kluis is versleuteld met één *user key*. Denk
je dat die gelekt is (een toestel dat in verkeerde handen was terwijl de kluis openstond, een
gestolen export, een overgenomen server), dan volstaat een nieuw master password niet: dat pakt
dezelfde sleutel enkel opnieuw in. Een sleutelrotatie maakt een **nieuwe user key** en versleutelt
alles opnieuw, zoals *Ook mijn encryptiesleutel vervangen* in Bitwarden.

## Wat er vervangen wordt

Alles wat met je user key versleuteld is, in één keer:

- je items, met hun versies (itemgeschiedenis), de sleutels en namen van hun bijlagen, en items in
  de prullenbak of het archief;
- mappen, Sends (de sleutel van elke Send; de link die je deelde blijft werken);
- noodtoegang: elke vertrouwde persoon krijgt de nieuwe sleutel, versleuteld voor zijn publieke sleutel;
- notities, met hun versies en bijlagen;
- de Configs-kluis, met versies;
- het browserprofiel van VaultX Invuller (bladwijzers, instellingen);
- de private key van je sleutelpaar.

Het **sleutelpaar blijft**: je vingerafdrukzin verandert niet, en gedeelde kluizen (de
organisatiesleutel is versleuteld met je publieke sleutel) blijven gewoon werken. De inhoud van
bijlagen bij items verandert ook niet: die hebben elk hun eigen sleutel, enkel die sleutel wordt
opnieuw versleuteld.

VaultX ziet daarbij nooit een sleutel: je browser ontsleutelt en versleutelt alles, de server
vervangt enkel blobs.

## Wat je merkt

- Alle apparaten worden afgemeld, zoals na een nieuw master password: de Bitwarden-apps, VaultX
  Invuller, VaultX Sync in Obsidian en andere tabbladen met de webkluis. Meld daar opnieuw aan.
- *Ontgrendelen met Authentik* in de Invuller wordt ingetrokken; zet het daarna opnieuw aan.
- Open aanvragen *Inloggen met apparaat* worden geweigerd.
- Een tabblad met *Notities* of de *Configs-kluis* dat nog openstond met de vorige sleutel, kan
  niets meer opslaan: het krijgt de melding dat de sleutel vervangen is. Vergrendel en ontgrendel
  daar opnieuw. Zo komt er nooit iets met de oude sleutel bij.

## Back-up en ongedaan maken

De oude stand blijft **7 dagen** bewaard, versleuteld met de oude sleutel. Zolang er sindsdien
niets veranderde (geen item, notitie, config, ... gewijzigd, en geen nieuw master password), kan je
de rotatie **ongedaan maken**: alles komt terug zoals ervoor, **ook je vorige master password**, en
alle apparaten worden opnieuw afgemeld.

Rotatie omdat je denkt dat je oude sleutel gelekt is? **Wis de back-up dan meteen**: wie de oude
sleutel heeft, kan die back-up lezen zolang ze bestaat. Een volgende rotatie wist de back-up van de
vorige ook. Na 7 dagen ruimt VaultX ze zelf op (elk uur nagekeken).

## Hoe het werkt

1. **Starten** met je master password. Een rotatie die nog liep, valt weg. Kan het niet (bv. een
   bijlage in het oude formaat zonder eigen sleutel, of de nieuwere v2-sleutels van een
   Bitwarden-app), dan zegt VaultX waarom.
2. Je browser vraagt per soort de rijen op, ontsleutelt ze met de oude sleutel, versleutelt ze met
   een nieuwe, **controleert** dat de nieuwe versie weer hetzelfde geeft, en zet ze klaar. Met elke
   rij stuurt hij de versie die hij las (revisie of revisiedatum).
3. **Vervangen**, opnieuw met je master password: in één transactie, onder het slot van je kluis.
   Ontbreekt er iets, of veranderde iets intussen (een ander toestel bewaarde een notitie), dan
   verandert er niets en zet je browser enkel dat opnieuw klaar. Wat intussen verwijderd werd,
   valt gewoon weg.

Klaarzetten mag hoogstens 2 uur duren. Breek je af of sluit je het tabblad, dan ruimt VaultX het
klaargezette op.

## Opslag

Tijdens het klaarzetten en zolang de back-up bestaat, staat alles wat de user key versleutelt
**twee keer** in de database (nieuw en oud), ook de inhoud van bijlagen bij notities. Met veel of
grote bijlagen bij notities groeit de database (en de nachtelijke `pg_dump`) dus tijdelijk; wis de
back-up als je zeker bent.

## API

Voor de webkluis; met de sessie van de webinterface (cookie en CSRF-header), alles per gebruiker.

| Methode en pad | Wat |
|---|---|
| `GET /api/v1/me/vault/key-rotation` | Stand: `key_generation`, de lopende rotatie, de laatste (met `backup_until`), en waarom het niet kan (`blockers`) |
| `POST /api/v1/me/vault/key-rotation` | Starten: `{"master_password_hash"}`; geeft het id en per soort het aantal rijen |
| `GET .../key-rotation/{id}/rows?kind=...&after=...` | Rijen die nog klaargezet moeten worden (500 per pagina, `next` voor de volgende) |
| `PUT /api/v1/me/notes/key-rotation/{id}/rows` | Klaarzetten: `{"kind", "rows": [{"id", "stamp", "values"}]}` |
| `PUT /api/v1/me/notes/key-rotation/{id}/files/{file_id}` | Een bijlage van een notitie klaarzetten (de EncArrayBuffer, naam in `X-VaultX-File-Name`) |
| `POST .../key-rotation/{id}/commit` | Vervangen: zoals *Master password wijzigen*, plus `private_key`; 409 `key_rotation_incomplete` met `pending` per soort |
| `POST .../key-rotation/{id}/undo` | Ongedaan maken met de back-up: `{"master_password_hash"}` |
| `DELETE .../key-rotation/{id}` | Klaarzetten afbreken, of de back-up meteen wissen |

Soorten (`kind`): `cipher`, `cipher_version`, `attachment`, `folder`, `send`, `emergency`, `note`,
`note_version`, `note_file`, `config`, `config_version`, `profile`.

Het klaarzetten staat onder `/api/v1/me/notes/`, omdat nginx daar grotere aanvragen toelaat (30 MB
in `deploy/debian/nginx-vaultx.conf`, voor bijlagen van notities); de rest van de API houdt het bij
1 MB. Na de rotatie stuurt de webinterface bij het schrijven van notities en configs de header
`X-VaultX-Key-Generation` mee; past die niet meer bij de kluis, dan is het antwoord 409 `key_rotated`.

Audit: `vault.key_rotation.start`, `.commit` (aantallen per soort, afgemelde toestellen),
`.undo`, `.cancel`, `.backup_delete`.
